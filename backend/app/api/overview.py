from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from sqlalchemy import select

from app.api.deps import DB, User
from app.calls.service import percentile
from app.models import Call, CallbackRequest, Clinic

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("")
async def overview(
    user: User, db: DB, days: int = Query(default=30, ge=1, le=180), include_simulator: bool = False
) -> dict[str, Any]:
    clinic = await db.get(Clinic, user.clinic_id)
    assert clinic is not None
    tz = ZoneInfo(clinic.timezone)
    since = datetime.now(UTC) - timedelta(days=days)
    stmt = select(Call).where(Call.started_at >= since, Call.status == "ended")
    if not include_simulator:
        stmt = stmt.where(Call.channel != "simulator")
    calls = list(await db.scalars(stmt))

    per_day: dict[str, dict[str, int]] = {}
    for i in range(days, -1, -1):
        d = (datetime.now(tz) - timedelta(days=i)).date().isoformat()
        per_day[d] = {"total": 0, "booked": 0, "transferred": 0}
    outcomes: dict[str, int] = {}
    languages: dict[str, int] = {}
    for c in calls:
        d = c.started_at.astimezone(tz).date().isoformat()
        bucket = per_day.setdefault(d, {"total": 0, "booked": 0, "transferred": 0})
        bucket["total"] += 1
        if c.outcome in ("booked", "transferred"):
            bucket[c.outcome] += 1
        outcomes[c.outcome or "unknown"] = outcomes.get(c.outcome or "unknown", 0) + 1
        languages[c.language] = languages.get(c.language, 0) + 1

    total = len(calls)
    durations = [c.duration_seconds for c in calls if c.duration_seconds is not None]
    costs = [float(c.cost_usd) for c in calls if c.cost_usd is not None]
    voice_p50 = [
        float(c.latency_p50_ms)
        for c in calls
        if c.latency_p50_ms is not None and c.channel != "simulator"
    ]
    open_callbacks = len(
        list(await db.scalars(select(CallbackRequest.id).where(CallbackRequest.status == "open")))
    )
    return {
        "days": days,
        "total_calls": total,
        "booking_rate": (outcomes.get("booked", 0) / total) if total else None,
        "transfer_rate": (outcomes.get("transferred", 0) / total) if total else None,
        "avg_duration_seconds": sum(durations) / len(durations) if durations else None,
        "avg_cost_usd": sum(costs) / len(costs) if costs else None,
        "total_cost_usd": sum(costs),
        "latency_p50_ms": percentile(voice_p50, 50),
        "open_callbacks": open_callbacks,
        "per_day": [{"date": d, **v} for d, v in sorted(per_day.items())],
        "outcomes": outcomes,
        "languages": languages,
    }
