"""Picks the SchedulingProvider for a clinic. Spring analogue: a factory bean keyed by config."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import FieldCipher
from app.models import Clinic, ClinicIntegration
from app.scheduling.base import Interval, SchedulingError, SchedulingProvider
from app.scheduling.google import GoogleCalendarProvider
from app.scheduling.memory import in_memory_for
from app.scheduling.open_dental import OpenDentalProvider

# Tests and evals can pin a provider instance per clinic.
_overrides: dict[object, SchedulingProvider] = {}


def override_provider(clinic_id: object, provider: SchedulingProvider | None) -> None:
    if provider is None:
        _overrides.pop(clinic_id, None)
    else:
        _overrides[clinic_id] = provider


class UnavailableProvider:
    """Stands in when the configured calendar isn't connected: every operation fails cleanly,
    so non-scheduling tools (clinic info, transfer) keep working."""

    def __init__(self, name: str, reason: str) -> None:
        self.name = name
        self._reason = reason

    async def busy(self, *_: object) -> list[Interval]:
        raise SchedulingError(self._reason)

    async def create(self, *_: object) -> str:
        raise SchedulingError(self._reason)

    async def update(self, *_: object) -> None:
        raise SchedulingError(self._reason)

    async def cancel(self, *_: object) -> None:
        raise SchedulingError(self._reason)


async def provider_for(
    session: AsyncSession, clinic: Clinic, cipher: FieldCipher
) -> SchedulingProvider:
    if clinic.id in _overrides:
        return _overrides[clinic.id]
    if clinic.scheduling_provider == "in_memory":
        return in_memory_for(clinic.id)

    kind = {"google": "google_calendar", "open_dental": "open_dental"}[clinic.scheduling_provider]
    integration = await session.scalar(
        select(ClinicIntegration).where(ClinicIntegration.kind == kind)
    )
    if integration is None:
        return UnavailableProvider(
            clinic.scheduling_provider, f"{kind} is selected but not connected"
        )
    secret = cipher.decrypt(f"clinic_integrations.{kind}", integration.secret_enc) or ""

    s = get_settings()
    if clinic.scheduling_provider == "google":
        return GoogleCalendarProvider(
            s.google_client_id,
            s.google_client_secret,
            refresh_token=secret,
            default_calendar_id=str(integration.config.get("calendar_id", "primary")),
        )
    try:
        return OpenDentalProvider.from_integration(
            integration.config, secret, s.open_dental_developer_key, clinic.timezone
        )
    except SchedulingError as exc:
        return UnavailableProvider("open_dental", str(exc))
