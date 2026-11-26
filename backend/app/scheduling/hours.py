"""Opening hours: {"mon": [["08:00", "17:00"]], ...} in clinic local time."""

from datetime import date, datetime, time
from typing import Any
from zoneinfo import ZoneInfo

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _parse(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def windows_for_date(
    hours: dict[str, Any], day: date, tz: ZoneInfo
) -> list[tuple[datetime, datetime]]:
    """Open windows for a local date as tz-aware datetimes."""
    spans = hours.get(WEEKDAYS[day.weekday()]) or []
    return [
        (datetime.combine(day, _parse(a), tzinfo=tz), datetime.combine(day, _parse(b), tzinfo=tz))
        for a, b in spans
    ]


def is_open_at(hours: dict[str, Any], local_dt: datetime) -> bool:
    tz = local_dt.tzinfo
    assert isinstance(tz, ZoneInfo)
    return any(
        start <= local_dt < end for start, end in windows_for_date(hours, local_dt.date(), tz)
    )


def within_hours(hours: dict[str, Any], start: datetime, end: datetime) -> bool:
    tz = start.tzinfo
    assert isinstance(tz, ZoneInfo)
    return any(ws <= start and end <= we for ws, we in windows_for_date(hours, start.date(), tz))
