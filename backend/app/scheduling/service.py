"""Availability and booking. All writes happen inside the caller's tenant transaction.

Double booking is prevented twice:
1. Postgres EXCLUDE constraint on (clinic_id, practitioner_id, period &&) for booked rows,
   so two concurrent bookings of the same practitioner/time cannot both commit.
2. Inside the same transaction, right before writing to the external calendar, we re-read the
   external calendar's busy time for that exact interval (someone may have added an event in
   Google Calendar since we listed availability).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import FieldCipher, normalize_phone
from app.models import Appointment, Clinic, Practitioner
from app.scheduling.base import ExternalBooking, Interval, PractitionerRef, SchedulingProvider
from app.scheduling.hours import windows_for_date, within_hours

SLOT_STEP = timedelta(minutes=30)
MIN_LEAD = timedelta(hours=1)
SEARCH_DAYS = 14
EXCLUSION_VIOLATION = "23P01"


class SlotUnavailableError(Exception):
    pass


class InvalidRequestError(Exception):
    """Bad input from the agent (unknown service, time outside hours...). Message is caller-safe."""


@dataclass(frozen=True)
class Slot:
    start: datetime  # clinic-local, tz-aware
    end: datetime
    practitioner_id: UUID


@dataclass
class SchedulingService:
    session: AsyncSession
    clinic: Clinic
    cipher: FieldCipher
    provider: SchedulingProvider
    now: datetime
    # External events created in this transaction; cancelled if the transaction fails.
    created_external: list[tuple[PractitionerRef, str]] = field(default_factory=list)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.clinic.timezone)

    def service(self, code: str) -> dict[str, Any]:
        for s in self.clinic.services:
            if s["code"] == code:
                return s
        codes = ", ".join(s["code"] for s in self.clinic.services)
        raise InvalidRequestError(f"Unknown service code '{code}'. Valid codes: {codes}.")

    async def practitioners(self) -> list[Practitioner]:
        rows = await self.session.scalars(
            select(Practitioner).where(Practitioner.active.is_(True)).order_by(Practitioner.name)
        )
        return list(rows)

    @staticmethod
    def ref(p: Practitioner) -> PractitionerRef:
        return PractitionerRef(p.id, p.name, p.external_calendar_id, p.external_provider_id)

    async def _db_busy(
        self, start: datetime, end: datetime, exclude: UUID | None = None
    ) -> dict[UUID, list[Interval]]:
        stmt = select(Appointment).where(
            Appointment.status == "booked",
            Appointment.period.overlaps(Range(start, end, bounds="[)")),
        )
        busy: dict[UUID, list[Interval]] = {}
        for appt in await self.session.scalars(stmt):
            if appt.id == exclude:
                continue
            assert appt.period.lower and appt.period.upper
            busy.setdefault(appt.practitioner_id, []).append(
                Interval(appt.period.lower, appt.period.upper)
            )
        return busy

    async def find_slots(
        self, service_code: str, from_date: date, time_of_day: str, limit: int = 3
    ) -> list[Slot]:
        service = self.service(service_code)
        duration = timedelta(minutes=int(service["duration_min"]))
        earliest = self.now + MIN_LEAD
        today_local = self.now.astimezone(self.tz).date()
        day = max(from_date, today_local)
        practitioners = await self.practitioners()
        found: list[Slot] = []
        for _ in range(SEARCH_DAYS):
            windows = windows_for_date(self.clinic.hours, day, self.tz)
            if windows:
                day_start, day_end = windows[0][0], windows[-1][1]
                db_busy = await self._db_busy(day_start, day_end)
                ext_busy = {
                    p.id: await self.provider.busy(self.ref(p), day_start, day_end)
                    for p in practitioners
                }
                for ws, we in windows:
                    t = ws
                    while t + duration <= we:
                        if t >= earliest and _matches_time_of_day(t, time_of_day):
                            cand = Interval(t, t + duration)
                            for p in practitioners:
                                taken = db_busy.get(p.id, []) + ext_busy.get(p.id, [])
                                if not any(cand.overlaps(b) for b in taken):
                                    if _spread_ok(found, t):
                                        found.append(Slot(t, t + duration, p.id))
                                    break
                        if len(found) >= limit:
                            return found
                        t += SLOT_STEP
            day += timedelta(days=1)
        return found

    def _parse_local(self, value: str) -> datetime:
        try:
            naive = datetime.fromisoformat(value.strip())
        except ValueError as exc:
            raise InvalidRequestError(
                "Time must be YYYY-MM-DDTHH:MM as returned by check_availability."
            ) from exc
        return naive.replace(tzinfo=self.tz) if naive.tzinfo is None else naive.astimezone(self.tz)

    def _validate_window(self, start: datetime, duration: timedelta) -> None:
        if start < self.now + MIN_LEAD:
            raise InvalidRequestError(
                "That time is too soon or in the past. Please check availability again."
            )
        if not within_hours(self.clinic.hours, start, start + duration):
            raise InvalidRequestError(
                "That time is outside opening hours. Please check availability again."
            )

    async def _free_practitioners(
        self, interval: Interval, exclude: UUID | None, prefer: UUID | None
    ) -> list[Practitioner]:
        db_busy = await self._db_busy(interval.start, interval.end, exclude=exclude)
        free = [
            p
            for p in await self.practitioners()
            if not any(interval.overlaps(b) for b in db_busy.get(p.id, []))
        ]
        free.sort(key=lambda p: p.id != prefer)
        return free

    async def book(
        self,
        service_code: str,
        start_value: str,
        patient_name: str,
        phone: str,
        reason: str,
        call_id: UUID | None,
    ) -> tuple[Appointment, Practitioner]:
        service = self.service(service_code)
        duration = timedelta(minutes=int(service["duration_min"]))
        start = self._parse_local(start_value)
        self._validate_window(start, duration)
        interval = Interval(start, start + duration)
        phone_norm = normalize_phone(phone)

        for p in await self._free_practitioners(interval, exclude=None, prefer=None):
            appt = Appointment(
                id=uuid4(),
                clinic_id=self.clinic.id,
                practitioner_id=p.id,
                service_code=service_code,
                reason_category=reason,
                period=Range(interval.start, interval.end, bounds="[)"),
                status="booked",
                patient_name_enc=self.cipher.encrypt(
                    "appointments.patient_name", patient_name.strip()
                ),
                patient_phone_enc=self.cipher.encrypt("appointments.patient_phone", phone_norm),
                patient_phone_bidx=self.cipher.blind_index("phone", phone_norm),
                external_provider=self.provider.name,
                created_by_call_id=call_id,
            )
            if not await self._insert(appt):
                continue  # lost a race for this practitioner; try the next one
            # In-transaction re-check against the clinic's real calendar.
            busy = await self.provider.busy(self.ref(p), interval.start, interval.end)
            if any(interval.overlaps(b) for b in busy):
                await self.session.delete(appt)
                await self.session.flush()
                continue
            appt.external_id = await self.provider.create(
                self.ref(p), self._booking(appt, service, patient_name, phone_norm)
            )
            self.created_external.append((self.ref(p), appt.external_id))
            await self.session.flush()
            return appt, p
        raise SlotUnavailableError()

    async def _insert(self, appt: Appointment) -> bool:
        try:
            async with self.session.begin_nested():  # SAVEPOINT: a violation doesn't kill the tx
                self.session.add(appt)
                await self.session.flush()
        except IntegrityError as exc:
            if _sqlstate(exc) == EXCLUSION_VIOLATION:
                return False
            raise
        return True

    def _booking(
        self, appt: Appointment, service: dict[str, Any], name: str, phone: str
    ) -> ExternalBooking:
        assert appt.period.lower and appt.period.upper
        parts = name.split()
        display = parts[0] + (f" {parts[-1][0]}." if len(parts) > 1 else "")
        return ExternalBooking(
            appointment_id=appt.id,
            start=appt.period.lower,
            end=appt.period.upper,
            title=f"{service['name']} - {display}",
            description=f"Booked by DentaVoice AI receptionist.\nCallback: {phone}\nRef: {str(appt.id)[:8]}",
            patient_name=name,
            patient_phone=phone,
        )

    async def upcoming(self, patient_name: str, phone: str) -> list[Appointment]:
        """Future booked appointments matching the phone (blind index) and at least one name token."""
        phone_norm = normalize_phone(phone)
        rows = await self.session.scalars(
            select(Appointment)
            .where(
                Appointment.patient_phone_bidx == self.cipher.blind_index("phone", phone_norm),
                Appointment.status == "booked",
            )
            .order_by(Appointment.period)
        )
        wanted = {t.casefold() for t in patient_name.split()}
        found = []
        for appt in rows:
            assert appt.period.lower
            if appt.period.lower <= self.now:
                continue
            stored = self.cipher.decrypt("appointments.patient_name", appt.patient_name_enc) or ""
            if wanted & {t.casefold() for t in stored.split()}:
                found.append(appt)
        return found

    async def find_upcoming(self, patient_name: str, phone: str) -> Appointment | None:
        matches = await self.upcoming(patient_name, phone)
        return matches[0] if matches else None

    async def reschedule(
        self, appt: Appointment, new_start_value: str
    ) -> tuple[Appointment, Practitioner]:
        service = self.service(appt.service_code)
        duration = timedelta(minutes=int(service["duration_min"]))
        start = self._parse_local(new_start_value)
        self._validate_window(start, duration)
        interval = Interval(start, start + duration)
        old_practitioner_id, old_ext = appt.practitioner_id, appt.external_id
        name = self.cipher.decrypt("appointments.patient_name", appt.patient_name_enc) or ""
        phone = self.cipher.decrypt("appointments.patient_phone", appt.patient_phone_enc) or ""
        by_id = {p.id: p for p in await self.practitioners()}

        for p in await self._free_practitioners(
            interval, exclude=appt.id, prefer=old_practitioner_id
        ):
            busy = await self.provider.busy(self.ref(p), interval.start, interval.end)
            if old_ext and p.id == old_practitioner_id and appt.period.lower and appt.period.upper:
                own = Interval(appt.period.lower, appt.period.upper)
                busy = [b for b in busy if not (b.start == own.start and b.end == own.end)]
            if any(interval.overlaps(b) for b in busy):
                continue
            try:
                async with self.session.begin_nested():
                    appt.practitioner_id = p.id
                    appt.period = Range(interval.start, interval.end, bounds="[)")
                    await self.session.flush()
            except IntegrityError as exc:
                if _sqlstate(exc) == EXCLUSION_VIOLATION:
                    await self.session.refresh(appt)
                    continue
                raise
            booking = self._booking(appt, service, name, phone)
            if old_ext and p.id == old_practitioner_id:
                await self.provider.update(self.ref(p), old_ext, booking)
            else:
                if old_ext and old_practitioner_id in by_id:
                    await self.provider.cancel(self.ref(by_id[old_practitioner_id]), old_ext)
                appt.external_id = await self.provider.create(self.ref(p), booking)
                self.created_external.append((self.ref(p), appt.external_id))
            await self.session.flush()
            return appt, p
        raise SlotUnavailableError()

    async def cancel(self, appt: Appointment) -> None:
        appt.status = "cancelled"
        await self.session.flush()
        if appt.external_id:
            p = await self.session.get(Practitioner, appt.practitioner_id)
            if p is not None:
                await self.provider.cancel(self.ref(p), appt.external_id)


def _matches_time_of_day(t: datetime, time_of_day: str) -> bool:
    if time_of_day == "morning":
        return t.hour < 12
    if time_of_day == "afternoon":
        return t.hour >= 12
    return True


def _spread_ok(found: list[Slot], t: datetime) -> bool:
    """Offer varied options: at least 2 hours apart on the same day."""
    return all(s.start.date() != t.date() or abs(t - s.start) >= timedelta(hours=2) for s in found)


def _sqlstate(exc: IntegrityError) -> str | None:
    orig = exc.orig
    for attr in ("sqlstate", "pgcode"):
        value = getattr(orig, attr, None)
        if value:
            return str(value)
    cause = getattr(orig, "__cause__", None)
    return getattr(cause, "sqlstate", None)
