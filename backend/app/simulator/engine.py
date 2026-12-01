"""Text simulator: the same agent (prompt, tools, model, safety rule) as the voice assistant,
driven by typed messages. Default dev loop, the dashboard's "Test agent" page, and the eval
harness all run through this class.

Per caller turn:
1. Deterministic safety check. A hit forces transfer_to_staff and a fixed reply; no LLM call.
2. Otherwise a manual tool loop: model -> tool calls (each in its own tenant transaction via
   run_tool) -> model, until the model answers in text.
Conversation state is persisted encrypted in simulator_sessions between turns. DB transactions
are never held open during a model call.
"""

import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from app.agent import language as lang_detect
from app.agent import prompt, safety
from app.agent.definition import AgentDefinition
from app.agent.runner import run_tool
from app.calls.service import finalize, service_names
from app.core.crypto import cipher_for
from app.core.pricing import token_cost
from app.db.session import tenant_session
from app.models import Call, Clinic, SimulatorSession
from app.scheduling.hours import is_open_at
from app.simulator.llm import LLM, LLMError, LLMResponse

MAX_TOOL_ROUNDS = 6
CONNECT_MARKER = "(The phone call has connected.)"


@dataclass
class TurnResult:
    reply: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    ended: bool = False
    transferred: bool = False
    forced_by_rule: str | None = None
    latency_ms: int = 0
    error: str | None = None  # set when the model was unavailable (e.g. no API key)


@dataclass
class StartResult:
    call_id: UUID
    greeting: str


class Simulator:
    def __init__(self, definition: AgentDefinition, llm: LLM, model: str | None = None) -> None:
        self.definition = definition
        self.llm = llm
        self.model = model or definition.models.production

    async def start(
        self, clinic_id: UUID, language: str | None = None, now: datetime | None = None
    ) -> StartResult:
        now = now or datetime.now(UTC)
        async with tenant_session(clinic_id) as s:
            clinic = await s.get(Clinic, clinic_id)
            assert clinic is not None
            lang = language or clinic.default_language
            rendered = prompt.render(self.definition, clinic, now, lang)
            call = Call(
                id=uuid4(),
                clinic_id=clinic.id,
                channel="simulator",
                language=lang,
                agent_version=self.definition.version,
                started_at=now,
            )
            s.add(call)
            await s.flush()
            state = {
                "system": rendered.system,
                "messages": [
                    {"role": "user", "content": CONNECT_MARKER},
                    {"role": "assistant", "content": rendered.first_message},
                ],
                "transcript": [{"role": "assistant", "text": rendered.first_message, "t": 0.0}],
                "latencies": [],
                "usage": {},
                "started": now.isoformat(),
                "ended": False,
                "model": self.model,
            }
            cipher = cipher_for(clinic.id, clinic.wrapped_dek)
            s.add(
                SimulatorSession(
                    call_id=call.id, clinic_id=clinic.id, state_enc=_enc(cipher, state)
                )
            )
        return StartResult(call.id, rendered.first_message)

    async def say(
        self, clinic_id: UUID, call_id: UUID, text: str, now: datetime | None = None
    ) -> TurnResult:
        clock = time.perf_counter()
        now = now or datetime.now(UTC)
        state, clinic = await self._load(clinic_id, call_id)
        if state["ended"]:
            return TurnResult("This conversation has ended.", ended=True)
        t = (now - datetime.fromisoformat(state["started"])).total_seconds()
        state["messages"].append({"role": "user", "content": text})
        state["transcript"].append({"role": "user", "text": text, "t": round(t, 1)})
        turn_no = sum(1 for e in state["transcript"] if e["role"] == "user")

        # Each path appends its own assistant message(s) to state["messages"].
        hit = safety.check(self.definition, text)
        if hit is not None:
            result = await self._forced_transfer(state, clinic, call_id, hit, turn_no, now)
        else:
            result = await self._model_turn(state, clinic, call_id, now)
        if not result.reply:
            result.reply = "Sorry, could you say that again?"

        result.latency_ms = int((time.perf_counter() - clock) * 1000)
        state["latencies"].append(result.latency_ms)
        for tc in result.tool_calls:
            state["transcript"].append(
                {"role": "tool", "name": tc["name"], "ok": tc["ok"], "t": round(t, 1)}
            )
        state["transcript"].append({"role": "assistant", "text": result.reply, "t": round(t, 1)})
        state["ended"] = result.ended
        await self._save(clinic_id, call_id, state, forced=hit is not None)
        if result.ended:
            await self.end(clinic_id, call_id, now)
        return result

    async def _forced_transfer(
        self,
        state: dict[str, Any],
        clinic: Clinic,
        call_id: UUID,
        hit: safety.SafetyHit,
        turn: int,
        now: datetime,
    ) -> TurnResult:
        res = await run_tool(
            self.definition,
            clinic.id,
            call_id,
            "transfer_to_staff",
            {
                "reason": hit.reason,
                "summary": f"Safety rule '{hit.rule_id}' matched.",
                "caller_name": "",
                "callback_phone": "",
            },
            idempotency_key=f"forced:{call_id}:{turn}",
            now=now,
        )
        lines = self.definition.language(hit.language).lines
        if hit.reason == "emergency":
            open_now = is_open_at(clinic.hours, now.astimezone(ZoneInfo(clinic.timezone)))
            key = "emergency_transfer" if open_now else "emergency_after_hours"
        else:
            key = "clinical_transfer"
        reply = lines[key].format(emergency_number=clinic.emergency_number)
        state["messages"].append({"role": "assistant", "content": reply})
        return TurnResult(
            reply,
            [{"name": "transfer_to_staff", "ok": res.ok, "forced": True}],
            ended=True,
            transferred=res.ok,
            forced_by_rule=hit.rule_id,
        )

    async def _model_turn(
        self, state: dict[str, Any], clinic: Clinic, call_id: UUID, now: datetime
    ) -> TurnResult:
        defs = self.definition
        result = TurnResult("")
        replies: list[str] = []
        for _ in range(MAX_TOOL_ROUNDS):
            try:
                resp = await self.llm.create(
                    model=self.model,
                    system=state["system"],
                    tools=defs.tool_schemas,
                    messages=state["messages"],
                    max_tokens=defs.models.max_tokens,
                    effort=defs.models.effort,
                )
            except LLMError:
                return await self._fallback_transfer(
                    state, clinic, call_id, now, result, "low_confidence"
                )
            _add_usage(state, resp)
            if resp.refused or (not resp.text and not resp.tool_calls):
                return await self._fallback_transfer(
                    state, clinic, call_id, now, result, "out_of_scope"
                )
            state["messages"].append(resp.message)
            if resp.text:
                replies.append(resp.text)
            if not resp.tool_calls:
                break
            for tc in resp.tool_calls:
                name = tc["function"]["name"]
                args = _parse_args(tc["function"].get("arguments"))
                r = await run_tool(defs, clinic.id, call_id, name, args, tc["id"], now)
                # Chat Completions has no is_error flag; the prefix tells the model it failed.
                state["messages"].append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": r.text if r.ok else f"ERROR: {r.text}",
                    }
                )
                result.tool_calls.append(
                    {"name": name, "ok": r.ok, "input_keys": sorted(args.keys())}
                )
                if name == "transfer_to_staff" and r.ok:
                    result.transferred = result.ended = True
        else:
            return await self._fallback_transfer(
                state, clinic, call_id, now, result, "low_confidence"
            )
        result.reply = " ".join(replies).strip()
        return result

    async def _fallback_transfer(
        self,
        state: dict[str, Any],
        clinic: Clinic,
        call_id: UUID,
        now: datetime,
        result: TurnResult,
        reason: str,
    ) -> TurnResult:
        """Model unavailable, refused, or looped: hand off to a human rather than guess."""
        if state["messages"][-1]["role"] != "user":
            state["messages"].append({"role": "user", "content": "(system: transferring)"})
        res = await run_tool(
            self.definition,
            clinic.id,
            call_id,
            "transfer_to_staff",
            {
                "reason": reason,
                "summary": "Assistant could not continue.",
                "caller_name": "",
                "callback_phone": "",
            },
            idempotency_key=f"fallback:{call_id}:{len(state['messages'])}",
            now=now,
        )
        result.tool_calls.append({"name": "transfer_to_staff", "ok": res.ok, "forced": True})
        lang = self.definition.language(clinic.default_language)
        result.reply = lang.lines["clinical_transfer"]
        state["messages"].append({"role": "assistant", "content": result.reply})
        result.transferred = result.ended = True
        return result

    async def end(self, clinic_id: UUID, call_id: UUID, now: datetime | None = None) -> None:
        now = now or datetime.now(UTC)
        async with tenant_session(clinic_id) as s:
            clinic = await s.get(Clinic, clinic_id)
            call = await s.get(Call, call_id)
            sim = await s.get(SimulatorSession, call_id)
            if clinic is None or call is None or sim is None:
                raise KeyError("simulator session not found")
            if call.status == "ended":
                return
            cipher = cipher_for(clinic.id, clinic.wrapped_dek)
            state = json.loads(cipher.decrypt("simulator_sessions.state", sim.state_enc) or "{}")
            state["ended"] = True
            sim.state_enc = _enc(cipher, state)
            user_texts = [e["text"] for e in state["transcript"] if e["role"] == "user"]
            call.language = lang_detect.detect(user_texts, call.language)
            cost = token_cost(state["model"], state["usage"])
            await finalize(
                s,
                call,
                cipher,
                service_names(clinic.services),
                ended_at=now,
                transcript=state["transcript"],
                turn_latencies_ms=state["latencies"],
                cost_usd=cost.quantize(Decimal("0.00001")),
                cost_breakdown={
                    "llm": float(cost),
                    "model": state["model"],
                    "tokens": state["usage"],
                },
                latency_breakdown={"kind": "text_turn", "turns_ms": state["latencies"]},
                ended_reason="simulator-ended",
            )

    async def _load(self, clinic_id: UUID, call_id: UUID) -> tuple[dict[str, Any], Clinic]:
        async with tenant_session(clinic_id) as s:
            clinic = await s.get(Clinic, clinic_id)
            sim = await s.get(SimulatorSession, call_id)
            if clinic is None or sim is None:
                raise KeyError("simulator session not found")
            cipher = cipher_for(clinic.id, clinic.wrapped_dek)
            return json.loads(
                cipher.decrypt("simulator_sessions.state", sim.state_enc) or "{}"
            ), clinic

    async def _save(
        self, clinic_id: UUID, call_id: UUID, state: dict[str, Any], forced: bool
    ) -> None:
        async with tenant_session(clinic_id) as s:
            clinic = await s.get(Clinic, clinic_id)
            sim = await s.get(SimulatorSession, call_id)
            call = await s.get(Call, call_id)
            assert clinic and sim and call
            sim.state_enc = _enc(cipher_for(clinic.id, clinic.wrapped_dek), state)
            if forced:
                call.forced_transfer = True


def _enc(cipher: Any, state: dict[str, Any]) -> bytes:
    blob = cipher.encrypt("simulator_sessions.state", json.dumps(state, ensure_ascii=False))
    assert blob is not None
    return bytes(blob)


def _parse_args(raw: Any) -> dict[str, Any]:
    """Tool arguments arrive as a JSON string; malformed JSON becomes {} and the tool's own
    validation reports what is missing, so the model can retry."""
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _add_usage(state: dict[str, Any], resp: LLMResponse) -> None:
    for k, v in resp.usage.items():
        state["usage"][k] = state["usage"].get(k, 0) + int(v)
