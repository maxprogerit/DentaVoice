"""The tool backend the agent calls. Shared by the Vapi webhook, the simulator and the evals.

Each tool call:
1. Idempotency: if (clinic, idempotency_key) was seen, the stored result is returned unchanged.
   Vapi's toolCall.id / the simulator's tool_use id is the key.
2. Arguments are validated by a Pydantic model (Spring analogue: @Valid on a request DTO).
3. The handler runs inside the caller's tenant transaction.
4. The result text (spoken back by the agent, may contain PHI) is stored encrypted; a small
   non-PHI `facts` dict is stored in clear for outcomes and dashboards.
"""

import contextlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.definition import AgentDefinition
from app.agent.prompt import hours_lines
from app.core.crypto import FieldCipher, normalize_phone
from app.models import Call, CallbackRequest, Clinic, ToolInvocation
from app.scheduling.base import SchedulingError, SchedulingProvider
from app.scheduling.hours import is_open_at
from app.scheduling.service import InvalidRequestError, SchedulingService, SlotUnavailableError

MUTATING = {"book_appointment", "reschedule_appointment", "cancel_appointment", "transfer_to_staff"}


# ---------- argument models (DTO + validation) ----------


class _Phone(BaseModel):
    callback_phone: str

    @field_validator("callback_phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        digits = "".join(ch for ch in v if ch.isdigit())
        if not 7 <= len(digits) <= 15:
            raise ValueError("phone number must have 7 to 15 digits")
        return normalize_phone(v)


class GetClinicInfoArgs(BaseModel):
    topic: Literal["hours", "location", "services", "insurance", "all"] = "all"


class CheckAvailabilityArgs(BaseModel):
    service_code: str
    preferred_date: date
    time_of_day: Literal["morning", "afternoon", "any"] = "any"


class BookAppointmentArgs(_Phone):
    service_code: str
    start: str
    patient_name: str = Field(min_length=2, max_length=120)
    reason_category: Literal[
        "checkup_cleaning",
        "toothache",
        "broken_or_chipped_tooth",
        "cosmetic",
        "orthodontic_consult",
        "follow_up",
        "other",
    ] = "other"


class RescheduleArgs(_Phone):
    patient_name: str = Field(min_length=2, max_length=120)
    new_start: str


class CancelArgs(_Phone):
    patient_name: str = Field(min_length=2, max_length=120)
    # False (the default) only looks the appointment up, so a call made before the caller said
    # yes cannot cancel anything. The prompt asks for confirmation; this enforces it.
    confirmed: bool = False


class TransferArgs(BaseModel):
    reason: Literal[
        "emergency",
        "clinical_question",
        "caller_request",
        "angry_caller",
        "misunderstanding",
        "out_of_scope",
        "low_confidence",
    ]
    summary: str = Field(default="", max_length=500)
    caller_name: str = Field(default="", max_length=120)
    callback_phone: str = Field(default="", max_length=32)


# ---------- context and result ----------


@dataclass
class TransferAction:
    """Set when the call should be bridged to staff (Vapi live call control)."""

    number: str
    message: str


@dataclass
class ToolResult:
    text: str
    ok: bool = True
    facts: dict[str, Any] = field(default_factory=dict)
    transfer: TransferAction | None = None
    ends_call: bool = False


@dataclass
class ToolContext:
    session: AsyncSession
    clinic: Clinic
    cipher: FieldCipher
    call: Call
    provider: SchedulingProvider
    definition: AgentDefinition
    now: datetime  # UTC
    scheduling: SchedulingService = field(init=False)

    def __post_init__(self) -> None:
        self.scheduling = SchedulingService(
            self.session, self.clinic, self.cipher, self.provider, self.now
        )

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.clinic.timezone)

    def lang_line(self, key: str) -> str:
        line = self.definition.language(self.call.language).lines[key]
        return line.format(emergency_number=self.clinic.emergency_number)


def spoken_time(dt: datetime) -> str:
    return dt.strftime("%A, %B %d at %I:%M %p").replace(" 0", " ")


# ---------- handlers ----------


async def get_clinic_info(ctx: ToolContext, args: GetClinicInfoArgs) -> ToolResult:
    c = ctx.clinic
    parts = {
        "hours": "Opening hours: " + "; ".join(hours_lines(c)) + ".",
        "location": f"Address: {c.address}. Phone: {c.public_phone}.",
        "services": "Services: "
        + "; ".join(f"{s['name']} ({s['duration_min']} min, code {s['code']})" for s in c.services)
        + ".",
        "insurance": "Accepted insurance: "
        + (", ".join(c.insurance_accepted) or "none listed; staff can confirm coverage")
        + ".",
    }
    text = " ".join(parts.values()) if args.topic == "all" else parts[args.topic]
    return ToolResult(text, facts={"topic": args.topic})


async def check_availability(ctx: ToolContext, args: CheckAvailabilityArgs) -> ToolResult:
    slots = await ctx.scheduling.find_slots(
        args.service_code, args.preferred_date, args.time_of_day
    )
    if not slots:
        return ToolResult(
            "No open slots in the next two weeks for that request. Offer a different time of day or a transfer to staff.",
            ok=True,
            facts={"service_code": args.service_code, "slots": 0},
        )
    options = [
        f"{spoken_time(s.start)} (start={s.start.strftime('%Y-%m-%dT%H:%M')})" for s in slots
    ]
    return ToolResult(
        "Available: " + "; ".join(options) + ".",
        facts={"service_code": args.service_code, "slots": len(slots)},
    )


async def book_appointment(ctx: ToolContext, args: BookAppointmentArgs) -> ToolResult:
    appt, practitioner = await ctx.scheduling.book(
        args.service_code,
        args.start,
        args.patient_name,
        args.callback_phone,
        args.reason_category,
        ctx.call.id,
    )
    _remember_caller(ctx, args.patient_name, args.callback_phone)
    ctx.call.appointment_id = appt.id
    assert appt.period.lower
    start_local = appt.period.lower.astimezone(ctx.tz)
    service = ctx.scheduling.service(args.service_code)
    return ToolResult(
        f"Booked {service['name']} for {args.patient_name} on {spoken_time(start_local)} with {practitioner.name}. "
        f"Reference {str(appt.id)[:6].upper()}.",
        facts={
            "service_code": args.service_code,
            "start": start_local.isoformat(),
            "practitioner": practitioner.name,
            "appointment_id": str(appt.id),
            "reason_category": args.reason_category,
        },
    )


async def reschedule_appointment(ctx: ToolContext, args: RescheduleArgs) -> ToolResult:
    matches = await ctx.scheduling.upcoming(args.patient_name, args.callback_phone)
    if not matches:
        return ToolResult(
            "No upcoming appointment found for that name and phone number.",
            ok=False,
            facts={"found": False},
        )
    appt = matches[0]
    note = _more_note(ctx, matches)
    assert appt.period.lower
    old_start = appt.period.lower.astimezone(ctx.tz)
    appt, practitioner = await ctx.scheduling.reschedule(appt, args.new_start)
    _remember_caller(ctx, args.patient_name, args.callback_phone)
    ctx.call.appointment_id = appt.id
    assert appt.period.lower
    new_start = appt.period.lower.astimezone(ctx.tz)
    return ToolResult(
        f"Moved the appointment from {spoken_time(old_start)} to {spoken_time(new_start)} with {practitioner.name}.{note}",
        facts={
            "appointment_id": str(appt.id),
            "old_start": old_start.isoformat(),
            "start": new_start.isoformat(),
            "service_code": appt.service_code,
        },
    )


async def cancel_appointment(ctx: ToolContext, args: CancelArgs) -> ToolResult:
    matches = await ctx.scheduling.upcoming(args.patient_name, args.callback_phone)
    if not matches:
        return ToolResult(
            "No upcoming appointment found for that name and phone number.",
            ok=False,
            facts={"found": False},
        )
    appt = matches[0]
    note = _more_note(ctx, matches)
    assert appt.period.lower
    start = appt.period.lower.astimezone(ctx.tz)
    if not args.confirmed:
        return ToolResult(
            f"Found the appointment on {spoken_time(start)}.{note} Nothing has been cancelled yet. "
            "Read this back and ask the caller to confirm; only after a clear yes, call "
            "cancel_appointment again with confirmed true.",
            facts={"preview": True, "start": start.isoformat(), "service_code": appt.service_code},
        )
    await ctx.scheduling.cancel(appt)
    _remember_caller(ctx, args.patient_name, args.callback_phone)
    ctx.call.appointment_id = appt.id
    return ToolResult(
        f"Cancelled the appointment on {spoken_time(start)}.{note}",
        facts={
            "appointment_id": str(appt.id),
            "start": start.isoformat(),
            "service_code": appt.service_code,
        },
    )


async def transfer_to_staff(ctx: ToolContext, args: TransferArgs) -> ToolResult:
    clinic, call = ctx.clinic, ctx.call
    open_now = is_open_at(clinic.hours, ctx.now.astimezone(ctx.tz))
    urgent = args.reason == "emergency"
    can_bridge = open_now and call.channel == "phone" and bool(clinic.transfer_number)
    if args.caller_name or args.callback_phone:
        _remember_caller(ctx, args.caller_name or None, args.callback_phone or None)
    call.transfer_reason = args.reason

    if can_bridge:
        line = ctx.lang_line("emergency_transfer") if urgent else ""
        return ToolResult(
            "Transferring the caller to clinic staff now. Say one short sentence, then stop talking.",
            facts={"reason": args.reason, "mode": "live"},
            transfer=TransferAction(clinic.transfer_number, line),
        )

    ctx.session.add(
        CallbackRequest(
            clinic_id=clinic.id,
            call_id=call.id,
            reason=args.reason,
            urgent=urgent,
            caller_name_enc=ctx.cipher.encrypt(
                "callback_requests.caller_name", args.caller_name or None
            ),
            caller_phone_enc=ctx.cipher.encrypt(
                "callback_requests.caller_phone",
                normalize_phone(args.callback_phone) if args.callback_phone else None,
            ),
            summary_enc=ctx.cipher.encrypt("callback_requests.summary", args.summary or None),
        )
    )
    call.needs_callback = True
    if not open_now:
        text = (
            "The clinic is closed right now, so a live transfer is not possible. A message was taken and flagged "
            f"for the front desk{' as urgent' if urgent else ''}; staff will call back when the clinic opens."
        )
        if urgent:
            text += f" Remind the caller: if it is life-threatening, hang up and call {clinic.emergency_number}."
    else:
        text = "Staff have been alerted and will call the caller back within a few minutes."
        if not args.callback_phone:
            text += " Ask for the best callback number if you do not have it yet."
    return ToolResult(text, facts={"reason": args.reason, "mode": "callback", "open": open_now})


def _more_note(ctx: ToolContext, matches: list[Any]) -> str:
    """Several upcoming appointments: we act on the soonest and tell the agent about the others."""
    if len(matches) < 2:
        return ""
    others = ", ".join(spoken_time(a.period.lower.astimezone(ctx.tz)) for a in matches[1:4])
    return f" Note: this was the soonest of {len(matches)} upcoming appointments; the others are {others}. Tell the caller."


def _remember_caller(ctx: ToolContext, name: str | None, phone: str | None) -> None:
    call = ctx.call
    if name and call.patient_name_enc is None:
        call.patient_name_enc = ctx.cipher.encrypt("calls.patient_name", name.strip())
    if phone and call.caller_phone_enc is None:
        norm = normalize_phone(phone)
        call.caller_phone_enc = ctx.cipher.encrypt("calls.caller_phone", norm)
        call.caller_phone_bidx = ctx.cipher.phone_index(norm)


Handler = Callable[[ToolContext, Any], Awaitable[ToolResult]]
HANDLERS: dict[str, tuple[type[BaseModel], Handler]] = {
    "get_clinic_info": (GetClinicInfoArgs, get_clinic_info),
    "check_availability": (CheckAvailabilityArgs, check_availability),
    "book_appointment": (BookAppointmentArgs, book_appointment),
    "reschedule_appointment": (RescheduleArgs, reschedule_appointment),
    "cancel_appointment": (CancelArgs, cancel_appointment),
    "transfer_to_staff": (TransferArgs, transfer_to_staff),
}


async def execute_tool(
    ctx: ToolContext, name: str, raw_args: dict[str, Any] | str, idempotency_key: str
) -> ToolResult:
    existing = await ctx.session.scalar(
        select(ToolInvocation).where(ToolInvocation.idempotency_key == idempotency_key)
    )
    if existing is not None:
        stored = json.loads(
            ctx.cipher.decrypt("tool_invocations.result", existing.result_enc) or "{}"
        )
        return ToolResult(stored.get("text", ""), ok=existing.ok, facts=existing.facts)

    started = time.perf_counter()
    result = await _run(ctx, name, raw_args)
    ctx.session.add(
        ToolInvocation(
            clinic_id=ctx.clinic.id,
            call_id=ctx.call.id,
            idempotency_key=idempotency_key,
            tool_name=name,
            ok=result.ok,
            facts=result.facts,
            result_enc=ctx.cipher.encrypt(
                "tool_invocations.result", json.dumps({"text": result.text})
            )
            or b"",
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
    )
    await ctx.session.flush()
    return result


async def _run(ctx: ToolContext, name: str, raw_args: dict[str, Any] | str) -> ToolResult:
    if name not in HANDLERS:
        return ToolResult(f"Unknown tool {name}.", ok=False, facts={"error": "unknown_tool"})
    model, handler = HANDLERS[name]
    try:
        args = model.model_validate(json.loads(raw_args) if isinstance(raw_args, str) else raw_args)
    except (ValidationError, json.JSONDecodeError) as exc:
        # Field names only; never echo input values (they can be PHI).
        fields = (
            sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
            if isinstance(exc, ValidationError)
            else []
        )
        return ToolResult(
            f"Invalid arguments for {name}: check {', '.join(fields) or 'the JSON'}.",
            ok=False,
            facts={"error": "invalid_args", "fields": fields},
        )
    created_before = len(ctx.scheduling.created_external)
    try:
        # SAVEPOINT: if the handler fails halfway (e.g. calendar down after the row was inserted),
        # its DB writes are rolled back and the transaction stays usable.
        async with ctx.session.begin_nested():
            return await handler(ctx, args)
    except InvalidRequestError as exc:
        return ToolResult(str(exc), ok=False, facts={"error": "invalid_request"})
    except SlotUnavailableError:
        await compensate(ctx, created_before)
        return ToolResult(
            "That time was just taken. Check availability again and offer other options.",
            ok=False,
            facts={"error": "slot_unavailable"},
        )
    except SchedulingError:
        await compensate(ctx, created_before)
        return ToolResult(
            "The calendar is not reachable right now. Offer to transfer to staff.",
            ok=False,
            facts={"error": "calendar_unavailable"},
        )


async def compensate(ctx: ToolContext, keep: int = 0) -> None:
    """Cancel external events created after index `keep` (their DB rows were rolled back)."""
    while len(ctx.scheduling.created_external) > keep:
        practitioner, ext_id = ctx.scheduling.created_external.pop()
        with contextlib.suppress(SchedulingError):  # best effort; worst case an orphan event
            await ctx.provider.cancel(practitioner, ext_id)
