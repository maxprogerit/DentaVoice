"""Vapi server URL endpoint: POST /vapi/webhook.

Message shapes verified against Vapi's OpenAPI spec (2026-11-26): every request is
{"message": {"type": ..., "call": {...}, ...}}. Tool-call responses must be HTTP 200 with
{"results": [{"name", "toolCallId", "result" | "error"}]} and single-line string results.

Rules here:
- Authenticate first (Bearer credential, constant-time compare). Never log the body: it is PHI.
- Resolve the clinic on the backend: known Vapi call id -> signed dv_token (web calls) ->
  phone number id / number (inbound phone).
- Respond fast. Live-call control (transfers, forced "say") runs as a background task after the
  response is sent.
"""

import hmac
import logging
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from sqlalchemy import select, text

from app.agent import language as lang_detect
from app.agent import safety
from app.agent.definition import AgentDefinition, get_definition
from app.agent.runner import run_tool
from app.calls.service import finalize, service_names
from app.core.config import get_settings
from app.core.crypto import cipher_for, normalize_phone
from app.db.session import get_sessionmaker, tenant_session
from app.models import Call, Clinic
from app.scheduling.hours import is_open_at
from app.vapi.variables import call_variables, clinic_from_token

log = logging.getLogger(__name__)
router = APIRouter(tags=["vapi"])


def _authorized(request: Request) -> bool:
    secret = get_settings().vapi_webhook_secret
    bearer = request.headers.get("authorization", "")
    legacy = request.headers.get("x-vapi-secret", "")
    return hmac.compare_digest(bearer, f"Bearer {secret}") or (
        bool(legacy) and hmac.compare_digest(legacy, secret)
    )


@router.post("/vapi/webhook")
async def vapi_webhook(request: Request, background: BackgroundTasks) -> dict[str, Any]:
    if not _authorized(request):
        raise HTTPException(401, "unauthorized")
    body = await request.json()
    msg: dict[str, Any] = body.get("message") or {}
    kind = str(msg.get("type") or "")
    definition = get_definition()

    if kind == "assistant-request":
        return await _assistant_request(definition, msg)

    resolved = await _resolve_clinic(msg)
    if resolved is None:
        log.warning("vapi webhook: clinic not resolved", extra={"vapi_type": kind})
        if kind == "tool-calls":
            return {
                "results": [
                    {
                        "name": _tool_name(tc),
                        "toolCallId": tc.get("id", ""),
                        "error": "This line is not configured.",
                    }
                    for tc in msg.get("toolCallList") or []
                ]
            }
        return {}
    clinic_id, token_lang = resolved
    call_id = await _ensure_call(msg, clinic_id, token_lang)

    if kind == "tool-calls":
        return await _tool_calls(definition, msg, clinic_id, call_id, background)
    if kind.startswith("transcript"):
        await _transcript(definition, msg, clinic_id, call_id, background)
    elif kind == "end-of-call-report":
        await _end_of_call(msg, clinic_id, call_id)
    return {}


# ---------- clinic + call resolution ----------


async def _resolve_clinic(msg: dict[str, Any]) -> tuple[UUID, str] | None:
    call = msg.get("call") or {}
    async with get_sessionmaker()() as s:
        if call.get("id"):
            cid = await s.scalar(text("SELECT dv_clinic_by_vapi_call(:v)"), {"v": call["id"]})
            if cid:
                return cid, ""
        token = ((call.get("assistantOverrides") or {}).get("variableValues") or {}).get("dv_token")
        from_token = clinic_from_token(token)
        if from_token:
            return from_token
        phone = msg.get("phoneNumber") or call.get("phoneNumber") or {}
        phone_id = call.get("phoneNumberId") or phone.get("id")
        number = phone.get("number")
        if phone_id or number:
            cid = await s.scalar(
                text("SELECT dv_clinic_by_vapi_phone(:i, :n)"), {"i": phone_id, "n": number}
            )
            if cid:
                return cid, ""
    return None


async def _ensure_call(msg: dict[str, Any], clinic_id: UUID, token_lang: str) -> UUID:
    call_obj = msg.get("call") or {}
    vapi_id = call_obj.get("id")
    async with tenant_session(clinic_id) as s:
        clinic = await s.get(Clinic, clinic_id)
        assert clinic is not None
        existing = (
            await s.scalar(select(Call).where(Call.vapi_call_id == vapi_id)) if vapi_id else None
        )
        control = (call_obj.get("monitor") or {}).get("controlUrl")
        if existing is not None:
            if control and not existing.control_url:
                existing.control_url = control
            return existing.id
        cipher = cipher_for(clinic.id, clinic.wrapped_dek)
        customer = (call_obj.get("customer") or msg.get("customer") or {}).get("number")
        call = Call(
            id=uuid4(),
            clinic_id=clinic.id,
            vapi_call_id=vapi_id,
            channel="web" if call_obj.get("type") == "webCall" else "phone",
            language=token_lang or clinic.default_language,
            agent_version=get_definition().version,
            started_at=_ts(call_obj.get("startedAt")) or datetime.now(UTC),
            control_url=control,
        )
        if customer:
            norm = normalize_phone(customer)
            call.caller_phone_enc = cipher.encrypt("calls.caller_phone", norm)
            call.caller_phone_bidx = cipher.blind_index("phone", norm)
        s.add(call)
        return call.id


async def _assistant_request(definition: AgentDefinition, msg: dict[str, Any]) -> dict[str, Any]:
    """Inbound phone call to a number with no fixed assistant: pick the clinic by number."""
    s = get_settings()
    resolved = await _resolve_clinic(msg)
    if resolved is None or not s.vapi_assistant_id:
        return {"error": "Sorry, this number is not in service."}
    async with tenant_session(resolved[0]) as session:
        clinic = await session.get(Clinic, resolved[0])
        assert clinic is not None
        variables = call_variables(definition, clinic)
    return {"assistantId": s.vapi_assistant_id, "assistantOverrides": {"variableValues": variables}}


# ---------- handlers ----------


def _tool_name(tc: dict[str, Any]) -> str:
    return str((tc.get("function") or {}).get("name") or "")


async def _tool_calls(
    definition: AgentDefinition,
    msg: dict[str, Any],
    clinic_id: UUID,
    call_id: UUID,
    background: BackgroundTasks,
) -> dict[str, Any]:
    results = []
    for tc in msg.get("toolCallList") or []:
        name = _tool_name(tc)
        args = (tc.get("function") or {}).get("arguments") or {}
        res = await run_tool(definition, clinic_id, call_id, name, args, f"vapi:{tc.get('id')}")
        entry: dict[str, Any] = {"name": name, "toolCallId": tc.get("id", "")}
        entry["result" if res.ok else "error"] = " ".join(res.text.split())  # flat, single line
        results.append(entry)
        if res.transfer is not None:
            background.add_task(
                _control,
                clinic_id,
                call_id,
                {
                    "type": "transfer",
                    "destination": {"type": "number", "number": res.transfer.number},
                    **({"content": res.transfer.message} if res.transfer.message else {}),
                },
            )
    return {"results": results}


async def _transcript(
    definition: AgentDefinition,
    msg: dict[str, Any],
    clinic_id: UUID,
    call_id: UUID,
    background: BackgroundTasks,
) -> None:
    """Deterministic safety rule on every final caller utterance; can force a transfer."""
    if msg.get("role") != "user" or msg.get("transcriptType") != "final":
        return
    hit = safety.check(definition, str(msg.get("transcript") or ""))
    if hit is None:
        return
    async with tenant_session(clinic_id) as s:
        already = await s.get(Call, call_id)
        if already is None or already.forced_transfer or already.status == "ended":
            return  # at most one forced transfer per call
    res = await run_tool(
        definition,
        clinic_id,
        call_id,
        "transfer_to_staff",
        {
            "reason": hit.reason,
            "summary": f"Safety rule '{hit.rule_id}' matched.",
            "caller_name": "",
            "callback_phone": "",
        },
        f"forced:{call_id}",  # at most one forced transfer per call
    )
    async with tenant_session(clinic_id) as s:
        call = await s.get(Call, call_id)
        clinic = await s.get(Clinic, clinic_id)
        assert call and clinic
        call.forced_transfer = True
        lines = definition.language(hit.language).lines
        open_now = is_open_at(clinic.hours, datetime.now(UTC).astimezone(ZoneInfo(clinic.timezone)))
        key = (
            "clinical_transfer"
            if hit.reason != "emergency"
            else ("emergency_transfer" if open_now else "emergency_after_hours")
        )
        line = lines[key].format(emergency_number=clinic.emergency_number)
    log.info("forced transfer by safety rule", extra={"rule": hit.rule_id, "call_id": str(call_id)})
    if res.transfer is not None:
        background.add_task(
            _control,
            clinic_id,
            call_id,
            {
                "type": "transfer",
                "destination": {"type": "number", "number": res.transfer.number},
                "content": line,
            },
        )
    else:  # closed or web call: say the line, then hang up; staff call back
        background.add_task(
            _control,
            clinic_id,
            call_id,
            {"type": "say", "content": line, "endCallAfterSpoken": True},
        )


async def _end_of_call(msg: dict[str, Any], clinic_id: UUID, call_id: UUID) -> None:
    artifact = msg.get("artifact") or {}
    transcript: list[dict[str, Any]] = []
    for m in artifact.get("messages") or []:
        role = m.get("role")
        t = round(float(m.get("secondsFromStart") or 0), 1)
        if role == "user":
            transcript.append({"role": "user", "text": m.get("message", ""), "t": t})
        elif role in ("bot", "assistant"):
            transcript.append({"role": "assistant", "text": m.get("message", ""), "t": t})
        elif role == "tool_calls":
            for tc in m.get("toolCalls") or []:
                transcript.append({"role": "tool", "name": _tool_name(tc), "ok": True, "t": t})
    perf = artifact.get("performanceMetrics") or {}
    turns = [
        float(tl["turnLatency"])
        for tl in perf.get("turnLatencies") or []
        if tl.get("turnLatency") and not tl.get("unmeasured")
    ]
    breakdown = {"kind": "voice_turn", "turns_ms": turns} | {
        k: perf[k]
        for k in (
            "modelLatencyAverage",
            "voiceLatencyAverage",
            "transcriberLatencyAverage",
            "endpointingLatencyAverage",
            "turnLatencyAverage",
        )
        if k in perf
    }
    costs = {str(c.get("type")): c.get("cost") for c in msg.get("costs") or [] if c.get("type")}
    async with tenant_session(clinic_id) as s:
        clinic = await s.get(Clinic, clinic_id)
        call = await s.get(Call, call_id)
        assert clinic and call
        if call.status == "ended":
            return
        started = _ts(msg.get("startedAt"))
        if started:
            call.started_at = started
        call.language = lang_detect.detect(
            [e["text"] for e in transcript if e["role"] == "user"], call.language
        )
        await finalize(
            s,
            call,
            cipher_for(clinic.id, clinic.wrapped_dek),
            service_names(clinic.services),
            ended_at=_ts(msg.get("endedAt")) or datetime.now(UTC),
            transcript=transcript,
            turn_latencies_ms=turns,
            cost_usd=msg.get("cost"),
            cost_breakdown=costs or None,
            latency_breakdown=breakdown,
            ended_reason=str(msg.get("endedReason") or "")[:128] or None,
        )


async def _control(clinic_id: UUID, call_id: UUID, command: dict[str, Any]) -> None:
    """POST a live-call-control command to the call's controlUrl."""
    async with tenant_session(clinic_id) as s:
        call = await s.get(Call, call_id)
        url = call.control_url if call else None
    if not url:
        log.warning(
            "no controlUrl for call; cannot send command",
            extra={"call_id": str(call_id), "command": command["type"]},
        )
        return
    try:
        async with httpx.AsyncClient(timeout=5) as http:
            resp = await http.post(url, json=command)
        log.info(
            "vapi control command",
            extra={"call_id": str(call_id), "command": command["type"], "status": resp.status_code},
        )
    except httpx.HTTPError as exc:
        log.warning(
            "vapi control failed", extra={"call_id": str(call_id), "error": type(exc).__name__}
        )


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
