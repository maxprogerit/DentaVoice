"""Attach a Twilio number you own to a clinic through Vapi.

    uv run python -m app.vapi.phone --clinic bright-smile --number +12155550142

Imports the number into Vapi (POST https://api.vapi.ai/phone-number, provider "twilio") with no
fixed assistant and our webhook as its server, so every inbound call sends an assistant-request.
The backend then picks the clinic by phone number and answers with the shared assistant plus that
clinic's variables. Finally stores the Vapi phone-number id on the clinic (routing key).

Needs VAPI_API_KEY, PUBLIC_API_URL (https), VAPI_SERVER_CREDENTIAL_ID, and TWILIO_ACCOUNT_SID +
TWILIO_AUTH_TOKEN in the environment. Field names verified against Vapi's OpenAPI
CreateTwilioPhoneNumberDTO (2026-11-26).
"""

import argparse
import asyncio
import os
import sys

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import get_settings
from app.core.crypto import normalize_phone
from app.db.session import get_owner_engine
from app.models import Clinic


async def main(slug: str, number: str) -> None:
    s = get_settings()
    sid, token = os.environ.get("TWILIO_ACCOUNT_SID"), os.environ.get("TWILIO_AUTH_TOKEN")
    if not (s.vapi_api_key and sid and token and s.public_api_url.startswith("https://")):
        sys.exit(
            "Set VAPI_API_KEY, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and an https PUBLIC_API_URL"
        )
    e164 = normalize_phone(number)
    server: dict[str, object] = {"url": f"{s.public_api_url.rstrip('/')}/vapi/webhook"}
    if s.vapi_server_credential_id:
        server["credentialId"] = s.vapi_server_credential_id
    payload = {
        "provider": "twilio",
        "number": e164,
        "twilioAccountSid": sid,
        "twilioAuthToken": token,
        "name": f"dentavoice-{s.app_env}-{slug}",  # label only; never PHI
        "smsEnabled": False,
        "server": server,
    }
    async with httpx.AsyncClient(
        base_url=s.vapi_api_base, timeout=30, headers={"Authorization": f"Bearer {s.vapi_api_key}"}
    ) as http:
        resp = await http.post("/phone-number", json=payload)
    if resp.status_code >= 300:
        sys.exit(f"Vapi returned HTTP {resp.status_code}: {resp.text[:300]}")
    phone_id = resp.json()["id"]
    maker = async_sessionmaker(get_owner_engine(), expire_on_commit=False)
    async with maker() as session, session.begin():
        clinic = await session.scalar(select(Clinic).where(Clinic.slug == slug))
        if clinic is None:
            sys.exit(f"unknown clinic {slug}")
        clinic.vapi_phone_number_id = phone_id
        clinic.inbound_number = e164
    print(f"{e164} -> {slug} (vapi phone number {phone_id})")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--clinic", required=True)
    p.add_argument("--number", required=True)
    a = p.parse_args()
    asyncio.run(main(a.clinic, a.number))
