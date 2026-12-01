from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from app.core.crypto import (
    FieldCipher,
    cipher_for,
    mask_phone,
    new_wrapped_dek,
    normalize_phone,
    phone_match_key,
)


def test_roundtrip_and_binding() -> None:
    clinic_a, clinic_b = uuid4(), uuid4()
    wrapped = new_wrapped_dek()
    a = cipher_for(clinic_a, wrapped)
    blob = a.encrypt("calls.transcript", "Jane Doe, tooth pain")
    assert blob is not None and b"Jane" not in blob
    assert a.decrypt("calls.transcript", blob) == "Jane Doe, tooth pain"

    # Same key, different column: AAD mismatch.
    with pytest.raises(InvalidTag):
        a.decrypt("calls.summary", blob)
    # Same key material, different clinic: AAD mismatch.
    with pytest.raises(InvalidTag):
        cipher_for(clinic_b, wrapped).decrypt("calls.transcript", blob)


def test_nonce_is_random_and_none_passthrough() -> None:
    c = cipher_for(uuid4(), new_wrapped_dek())
    assert c.encrypt("f", "x") != c.encrypt("f", "x")
    assert c.encrypt("f", None) is None
    assert c.decrypt("f", None) is None


def test_blind_index_is_deterministic_per_clinic() -> None:
    wrapped = new_wrapped_dek()
    a: FieldCipher = cipher_for(uuid4(), wrapped)
    assert a.blind_index("phone", "+15551234567") == a.blind_index("phone", "+15551234567")
    assert a.blind_index("phone", "+15551234567") != a.blind_index("phone", "+15551234568")
    other = cipher_for(uuid4(), new_wrapped_dek())
    assert other.blind_index("phone", "+15551234567") != a.blind_index("phone", "+15551234567")


def test_phone_helpers() -> None:
    assert normalize_phone(" +1 (555) 123-4567 ") == "+15551234567"
    assert normalize_phone("555.123.4567") == "5551234567"


def test_phone_index_matches_every_spelling_of_a_number() -> None:
    c = cipher_for(uuid4(), new_wrapped_dek())
    key = c.phone_index("2155550202")
    for spelling in ("+12155550202", "1 (215) 555-0202", "215.555.0202", "+1 215 555 0202"):
        assert c.phone_index(spelling) == key, spelling
    assert c.phone_index("+381641234567") != key
    assert phone_match_key("+381 64 123 4567") == "381641234567"
    assert mask_phone("+15551234567") == "•••• 4567"
