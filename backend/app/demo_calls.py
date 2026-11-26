"""Synthetic call history so the dashboard has something to show right after seeding.

Every record is invented. Generated with a fixed random seed so demos are reproducible.
"""

import json
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.crypto import cipher_for, normalize_phone
from app.db.session import get_owner_engine
from app.models import Call, CallbackRequest, Clinic

_NAMES = [
    "Maria Lopez",
    "John Carter",
    "Aisha Khan",
    "Pedro Alvarez",
    "Olga Ivanova",
    "Sam Lee",
    "Grace Kim",
    "Luis Romero",
    "Nina Petrova",
    "Tom Becker",
]
_OUTCOMES = [
    ("booked", 0.55),
    ("no_action", 0.15),
    ("transferred", 0.15),
    ("rescheduled", 0.1),
    ("cancelled", 0.05),
]


async def seed_demo_calls(
    clinic_ids: list[UUID], days: int = 21, per_day: tuple[int, int] = (2, 7)
) -> None:
    rng = random.Random(42)  # noqa: S311 - synthetic data, not security
    maker = async_sessionmaker(get_owner_engine(), expire_on_commit=False)
    now = datetime.now(UTC)
    async with maker() as s, s.begin():
        for cid in clinic_ids:
            clinic = await s.get(Clinic, cid)
            assert clinic
            cipher = cipher_for(clinic.id, clinic.wrapped_dek)
            langs = [clinic.default_language] * 6 + ["en", "es", "ru"]
            for d in range(days, 0, -1):
                for _ in range(rng.randint(*per_day)):
                    started = now - timedelta(
                        days=d, hours=rng.randint(0, 9), minutes=rng.randint(0, 59)
                    )
                    outcome = rng.choices([o for o, _ in _OUTCOMES], [w for _, w in _OUTCOMES])[0]
                    name = rng.choice(_NAMES)
                    phone = normalize_phone(f"+1555{rng.randint(1000000, 9999999)}")
                    duration = rng.uniform(45, 240)
                    p50 = rng.randint(780, 1250)
                    reason = (
                        rng.choice(["emergency", "clinical_question", "caller_request"])
                        if outcome == "transferred"
                        else None
                    )
                    summary = {
                        "booked": "Booked Checkup and cleaning (synthetic demo record).",
                        "rescheduled": "Rescheduled an appointment (synthetic demo record).",
                        "cancelled": "Cancelled an appointment (synthetic demo record).",
                        "transferred": f"Transferred to staff ({(reason or '').replace('_', ' ')}; synthetic demo record).",
                        "no_action": "Caller asked about hours. No changes made (synthetic demo record).",
                    }[outcome]
                    transcript = [
                        {
                            "role": "assistant",
                            "text": f"Thank you for calling {clinic.name}. I'm the clinic's AI assistant...",
                            "t": 0.0,
                        },
                        {"role": "user", "text": "(synthetic demo transcript)", "t": 4.2},
                        {"role": "assistant", "text": summary, "t": 9.8},
                    ]
                    call = Call(
                        id=uuid4(),
                        clinic_id=clinic.id,
                        channel=rng.choice(["phone", "phone", "web"]),
                        status="ended",
                        language=rng.choice(langs),
                        agent_version=1,
                        started_at=started,
                        ended_at=started + timedelta(seconds=duration),
                        duration_seconds=duration,
                        outcome=outcome,
                        transfer_reason=reason,
                        forced_transfer=reason == "emergency" and rng.random() < 0.5,
                        caller_phone_enc=cipher.encrypt("calls.caller_phone", phone),
                        caller_phone_bidx=cipher.blind_index("phone", phone),
                        patient_name_enc=cipher.encrypt("calls.patient_name", name),
                        summary_enc=cipher.encrypt("calls.summary", summary),
                        transcript_enc=cipher.encrypt("calls.transcript", json.dumps(transcript)),
                        turn_count=rng.randint(3, 9),
                        cost_usd=Decimal(str(round(duration / 60 * rng.uniform(0.09, 0.14), 4))),
                        cost_breakdown={"synthetic": True},
                        latency_p50_ms=p50,
                        latency_p95_ms=p50 + rng.randint(200, 700),
                        latency_breakdown={"kind": "voice_turn", "synthetic": True},
                        ended_reason="customer-ended-call",
                    )
                    s.add(call)
                    if outcome == "transferred" and rng.random() < 0.5:
                        await s.flush()
                        s.add(
                            CallbackRequest(
                                clinic_id=clinic.id,
                                call_id=call.id,
                                reason=reason or "caller_request",
                                urgent=reason == "emergency",
                                status="open" if d < 3 else "done",
                                caller_name_enc=cipher.encrypt(
                                    "callback_requests.caller_name", name
                                ),
                                caller_phone_enc=cipher.encrypt(
                                    "callback_requests.caller_phone", phone
                                ),
                                summary_enc=cipher.encrypt(
                                    "callback_requests.summary", "Synthetic demo callback."
                                ),
                            )
                        )
