"""Push the agent definition to Vapi (one assistant per environment).

    uv run python -m app.vapi.sync --dry-run     # print the assistant JSON, no network
    uv run python -m app.vapi.sync               # create (first run) or update VAPI_ASSISTANT_ID

Endpoints: POST https://api.vapi.ai/assistant, PATCH https://api.vapi.ai/assistant/{id},
auth "Authorization: Bearer <private key>".
"""

import argparse
import asyncio
import json
import sys

import httpx

from app.agent.definition import get_definition
from app.core.config import get_settings
from app.vapi.assistant import build_assistant


async def sync(dry_run: bool) -> None:
    s = get_settings()
    payload = build_assistant(
        get_definition(),
        env=s.app_env,
        api_base_url=s.public_api_url,
        credential_id=s.vapi_server_credential_id,
    )
    if dry_run:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return
    if not s.vapi_api_key:
        sys.exit("VAPI_API_KEY is not set")
    if not s.public_api_url.startswith("https://"):
        sys.exit("PUBLIC_API_URL must be the public https URL of your tunnel or deploy")
    if not s.vapi_server_credential_id:
        print(
            "warning: VAPI_SERVER_CREDENTIAL_ID not set; Vapi will call the webhook unauthenticated "
            "and the backend will reject it",
            file=sys.stderr,
        )
    headers = {"Authorization": f"Bearer {s.vapi_api_key}"}
    async with httpx.AsyncClient(base_url=s.vapi_api_base, headers=headers, timeout=30) as http:
        if s.vapi_assistant_id:
            resp = await http.patch(f"/assistant/{s.vapi_assistant_id}", json=payload)
        else:
            resp = await http.post("/assistant", json=payload)
    if resp.status_code >= 300:
        sys.exit(f"Vapi returned HTTP {resp.status_code}: {resp.text[:500]}")
    assistant_id = resp.json().get("id")
    print(
        f"assistant synced: {assistant_id} (agent version {payload['metadata']['agent_version']})"
    )
    if not s.vapi_assistant_id:
        print(f"add to .env: VAPI_ASSISTANT_ID={assistant_id}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--dry-run", action="store_true")
    asyncio.run(sync(p.parse_args().dry_run))
