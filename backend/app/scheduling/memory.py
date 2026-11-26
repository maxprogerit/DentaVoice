"""In-memory calendar for tests, evals and clinics without a connected calendar."""

from datetime import datetime
from uuid import UUID

from app.scheduling.base import ExternalBooking, Interval, PractitionerRef


class InMemoryProvider:
    name = "in_memory"

    def __init__(self) -> None:
        self.events: dict[UUID, dict[str, Interval]] = {}
        self.calls: list[str] = []  # operation log, handy for assertions

    def add_busy(self, practitioner_id: UUID, start: datetime, end: datetime, ext_id: str) -> None:
        """Simulate an event someone created directly in the clinic's calendar."""
        self.events.setdefault(practitioner_id, {})[ext_id] = Interval(start, end)

    async def busy(
        self, practitioner: PractitionerRef, start: datetime, end: datetime
    ) -> list[Interval]:
        self.calls.append("busy")
        window = Interval(start, end)
        return [iv for iv in self.events.get(practitioner.id, {}).values() if iv.overlaps(window)]

    async def create(self, practitioner: PractitionerRef, booking: ExternalBooking) -> str:
        self.calls.append("create")
        ext_id = f"mem-{booking.appointment_id.hex}"
        self.events.setdefault(practitioner.id, {})[ext_id] = Interval(booking.start, booking.end)
        return ext_id

    async def update(
        self, practitioner: PractitionerRef, external_id: str, booking: ExternalBooking
    ) -> None:
        self.calls.append("update")
        self.events.setdefault(practitioner.id, {})[external_id] = Interval(
            booking.start, booking.end
        )

    async def cancel(self, practitioner: PractitionerRef, external_id: str) -> None:
        self.calls.append("cancel")
        self.events.get(practitioner.id, {}).pop(external_id, None)


_registry: dict[UUID, InMemoryProvider] = {}


def in_memory_for(clinic_id: UUID) -> InMemoryProvider:
    """One process-wide in-memory calendar per clinic (dev only; resets on restart)."""
    return _registry.setdefault(clinic_id, InMemoryProvider())
