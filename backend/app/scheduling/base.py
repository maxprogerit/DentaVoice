"""The one abstraction in the codebase: where a clinic's calendar lives.

Spring analogue: an interface with several @Component implementations, picked per clinic
by a factory (app/scheduling/factory.py).

Our database is the source of truth for appointments DentaVoice books; the provider is the
clinic's real calendar, which we (1) read for busy time and (2) write our bookings into.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID


@dataclass(frozen=True)
class Interval:
    start: datetime  # tz-aware
    end: datetime

    def overlaps(self, other: "Interval") -> bool:
        return self.start < other.end and other.start < self.end


@dataclass(frozen=True)
class PractitionerRef:
    id: UUID
    name: str
    external_calendar_id: str | None = None
    external_provider_id: str | None = None


@dataclass(frozen=True)
class ExternalBooking:
    appointment_id: UUID
    start: datetime
    end: datetime
    title: str
    description: str
    # Practice-management systems (Open Dental) need a patient record; calendars ignore these.
    patient_name: str = ""
    patient_phone: str = ""


class SchedulingError(Exception):
    """The external calendar failed. The message is safe to log (no PHI)."""


class SchedulingProvider(Protocol):
    name: str

    async def busy(
        self, practitioner: PractitionerRef, start: datetime, end: datetime
    ) -> list[Interval]: ...

    async def create(self, practitioner: PractitionerRef, booking: ExternalBooking) -> str:
        """Create the event and return its external id. Must be idempotent per appointment_id."""
        ...

    async def update(
        self, practitioner: PractitionerRef, external_id: str, booking: ExternalBooking
    ) -> None: ...

    async def cancel(self, practitioner: PractitionerRef, external_id: str) -> None: ...
