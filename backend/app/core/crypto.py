"""Envelope encryption for PHI columns (AES-256-GCM).

- Each clinic has its own data key (DEK), stored wrapped (encrypted) in clinics.wrapped_dek.
- The DEK is wrapped by a key-encryption key (KEK). Dev: a local key from ENCRYPTION_KEK.
  Prod design: the KEK lives in AWS KMS and wrap/unwrap become KMS Encrypt/Decrypt calls
  (see docs/compliance/baa-plan.md). Only `LocalKeyWrapper` changes; callers don't.
- Field format: version(1) || nonce(12) || ciphertext+tag. The AAD binds a ciphertext to its
  clinic and column, so a value copied into another clinic's row or another column won't decrypt.
- Blind index: HMAC-SHA256 of a normalized value with a per-clinic subkey, for exact-match lookups
  (e.g. find an appointment by phone) without storing the phone in plaintext.
"""

import base64
import hashlib
import hmac
import os
from functools import lru_cache
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.config import get_settings

_VERSION = b"\x01"


class LocalKeyWrapper:
    def __init__(self, kek: bytes) -> None:
        if len(kek) != 32:
            raise ValueError("KEK must be 32 bytes")
        self._aead = AESGCM(kek)

    def wrap(self, dek: bytes) -> bytes:
        nonce = os.urandom(12)
        return _VERSION + nonce + self._aead.encrypt(nonce, dek, b"dek")

    def unwrap(self, wrapped: bytes) -> bytes:
        if wrapped[:1] != _VERSION:
            raise ValueError("unknown key version")
        return self._aead.decrypt(wrapped[1:13], wrapped[13:], b"dek")


@lru_cache
def get_key_wrapper() -> LocalKeyWrapper:
    return LocalKeyWrapper(base64.b64decode(get_settings().encryption_kek))


def new_wrapped_dek() -> bytes:
    return get_key_wrapper().wrap(AESGCM.generate_key(bit_length=256))


class FieldCipher:
    """Encrypts/decrypts PHI fields for one clinic."""

    def __init__(self, clinic_id: UUID, dek: bytes) -> None:
        self._clinic = str(clinic_id).encode()
        self._aead = AESGCM(dek)
        self._index_key = HKDF(
            algorithm=SHA256(), length=32, salt=None, info=b"dentavoice-blind-index"
        ).derive(dek)

    def _aad(self, field: str) -> bytes:
        return self._clinic + b"|" + field.encode()

    def encrypt(self, field: str, value: str | None) -> bytes | None:
        if value is None:
            return None
        nonce = os.urandom(12)
        return _VERSION + nonce + self._aead.encrypt(nonce, value.encode(), self._aad(field))

    def decrypt(self, field: str, blob: bytes | None) -> str | None:
        if blob is None:
            return None
        if blob[:1] != _VERSION:
            raise ValueError("unknown ciphertext version")
        return self._aead.decrypt(blob[1:13], blob[13:], self._aad(field)).decode()

    def blind_index(self, field: str, normalized_value: str) -> bytes:
        return hmac.new(
            self._index_key, field.encode() + b"|" + normalized_value.encode(), hashlib.sha256
        ).digest()

    def phone_index(self, phone: str) -> bytes:
        """Blind index for phone lookups; equal for every spelling of the same number."""
        return self.blind_index("phone", phone_match_key(phone))


_cipher_cache: dict[tuple[UUID, bytes], FieldCipher] = {}


def cipher_for(clinic_id: UUID, wrapped_dek: bytes) -> FieldCipher:
    key = (clinic_id, wrapped_dek)
    cipher = _cipher_cache.get(key)
    if cipher is None:
        cipher = FieldCipher(clinic_id, get_key_wrapper().unwrap(wrapped_dek))
        _cipher_cache[key] = cipher
    return cipher


def normalize_phone(raw: str) -> str:
    """Digits only, keeping a leading +. Storage and display form; lookups use phone_index."""
    raw = raw.strip()
    digits = "".join(ch for ch in raw if ch.isdigit())
    return ("+" if raw.startswith("+") else "") + digits


def phone_match_key(raw: str) -> str:
    """Comparison key for phone numbers: digits only, with the North American country code
    dropped, so "+1 215-555-0202", "12155550202" and "(215) 555-0202" match. Callers, Vapi
    caller ID (E.164) and the LLM all spell numbers differently."""
    digits = "".join(ch for ch in raw if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        return digits[1:]
    return digits


def mask_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = "".join(ch for ch in phone if ch.isdigit())
    return f"•••• {digits[-4:]}" if len(digits) >= 4 else "••••"
