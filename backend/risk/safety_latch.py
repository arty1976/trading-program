"""DB-persisted kill-switch and emergency-stop state."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.system import SafetyLatch
from backend.db.models.trade import AuditLog
from backend.security.masking import mask_string

KST = ZoneInfo("Asia/Seoul")
_AUTHENTICATION_PROOF = object()


class SafetyLatchType(StrEnum):
    KILL_SWITCH = "kill_switch"
    EMERGENCY_STOP = "emergency_stop"


class SafetyLatchState(StrEnum):
    NORMAL = "NORMAL"
    TRIPPED = "TRIPPED"


class SafetyLatchError(RuntimeError):
    """Base error for durable safety-latch operations."""


class SafetyLatchUnavailableError(SafetyLatchError):
    """Raised when persisted latch state cannot be established."""


class SafetyLatchTrippedError(SafetyLatchError):
    """Raised when one or more persisted latches are tripped."""


class SafetyLatchAuthenticationError(SafetyLatchError):
    """Raised when the privileged reset control cannot be authenticated."""


@dataclass(frozen=True)
class AuthenticatedSafetyControl:
    operator_name: str
    authenticated_at: datetime
    auth_method: str = "sha256_token"
    _proof: object = field(repr=False, compare=False, default=None)

    def __post_init__(self) -> None:
        if self._proof is not _AUTHENTICATION_PROOF:
            raise SafetyLatchAuthenticationError(
                "Authenticated safety control must be issued by the authenticator"
            )


@dataclass(frozen=True)
class SafetyLatchSnapshot:
    latch_type: SafetyLatchType
    state: SafetyLatchState
    reason: str | None
    tripped_at: datetime | None
    version: int


SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def _validate_actor(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 100:
        raise ValueError("operator_name is required and must be at most 100 characters")
    return value


def _validate_reason(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 500:
        raise ValueError("reason is required and must be at most 500 characters")
    return mask_string(value)


def authenticate_safety_control(
    *,
    operator_name: str,
    raw_token: str | None,
    settings: Any | None = None,
) -> AuthenticatedSafetyControl:
    """Authenticate a privileged reset without retaining the raw token."""
    if settings is None:
        from backend.config import get_settings

        settings = get_settings()
    operator_name = _validate_actor(operator_name)
    expected_hash = getattr(settings, "SAFETY_CONTROL_TOKEN_SHA256", None)
    if not expected_hash or not raw_token:
        raise SafetyLatchAuthenticationError("Safety reset authentication is not configured")
    supplied_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    if not hmac.compare_digest(expected_hash.lower(), supplied_hash):
        raise SafetyLatchAuthenticationError("Safety reset authentication failed")
    return AuthenticatedSafetyControl(
        operator_name=operator_name,
        authenticated_at=datetime.now(KST),
        _proof=_AUTHENTICATION_PROOF,
    )


class DurableSafetyLatchService:
    """Read and mutate durable latch state with fail-closed semantics."""

    def __init__(self, session_provider: SessionProvider | None = None) -> None:
        self._session_provider = session_provider

    def _session(self) -> AbstractAsyncContextManager[AsyncSession]:
        if self._session_provider is not None:
            return self._session_provider()
        from backend.db.session import get_session

        return get_session()

    async def read_all(self) -> dict[SafetyLatchType, SafetyLatchSnapshot]:
        try:
            async with self._session() as session:
                result = await session.execute(
                    select(SafetyLatch).where(
                        SafetyLatch.latch_type.in_(tuple(item.value for item in SafetyLatchType))
                    )
                )
                records = list(result.scalars())
        except Exception as exc:
            raise SafetyLatchUnavailableError(
                "Durable safety-latch state could not be read"
            ) from exc

        snapshots: dict[SafetyLatchType, SafetyLatchSnapshot] = {}
        try:
            for record in records:
                latch_type = SafetyLatchType(record.latch_type)
                snapshots[latch_type] = SafetyLatchSnapshot(
                    latch_type=latch_type,
                    state=SafetyLatchState(record.state),
                    reason=record.reason,
                    tripped_at=record.tripped_at,
                    version=record.version,
                )
        except (TypeError, ValueError) as exc:
            raise SafetyLatchUnavailableError("Durable safety-latch state is invalid") from exc

        missing = set(SafetyLatchType) - set(snapshots)
        if missing:
            raise SafetyLatchUnavailableError(
                "Durable safety-latch state is incomplete: "
                + ",".join(sorted(item.value for item in missing))
            )
        return snapshots

    async def assert_clear(self) -> dict[SafetyLatchType, SafetyLatchSnapshot]:
        snapshots = await self.read_all()
        tripped = [
            item.value for item, snapshot in snapshots.items()
            if snapshot.state is SafetyLatchState.TRIPPED
        ]
        if tripped:
            raise SafetyLatchTrippedError(
                "Durable safety latch is TRIPPED: " + ",".join(sorted(tripped))
            )
        return snapshots

    async def trip(
        self,
        latch_type: SafetyLatchType | str,
        *,
        actor: str,
        reason: str,
    ) -> SafetyLatchSnapshot:
        latch_type = SafetyLatchType(latch_type)
        actor = _validate_actor(actor)
        reason = _validate_reason(reason)
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                record = await self._locked_record(session, latch_type)
                record.state = SafetyLatchState.TRIPPED.value
                record.tripped_at = now
                record.tripped_by = actor
                record.reason = reason
                record.reset_at = None
                record.reset_by = None
                record.reset_reason = None
                record.updated_at = now
                record.version += 1
                session.add(
                    self._audit_record(
                        action="SAFETY_LATCH_TRIPPED",
                        latch_type=latch_type,
                        actor=actor,
                        reason=reason,
                        state=SafetyLatchState.TRIPPED,
                        timestamp=now,
                    )
                )
                await session.flush()
                snapshot = self._snapshot(record)
        except SafetyLatchUnavailableError:
            raise
        except Exception as exc:
            raise SafetyLatchUnavailableError(
                "Durable safety latch could not be tripped"
            ) from exc
        from backend.alerts.facade import enqueue_operational_alert
        from backend.alerts.alert_models import AlertSeverity
        from backend.config import get_settings

        trading_mode = str(get_settings().TRADING_MODE)
        await enqueue_operational_alert(
            event_type="SAFETY_LATCH_TRIPPED",
            severity=AlertSeverity.CRITICAL,
            title="Runtime safety latch tripped",
            message=f"{latch_type.value} entered TRIPPED state: {reason}",
            trading_mode=trading_mode,
            entity_type="safety_latch",
            entity_id=latch_type.value,
            dedupe_key=f"safety_latch:{latch_type.value}:tripped",
            details={"state": SafetyLatchState.TRIPPED.value, "actor": actor},
        )
        return snapshot

    async def reset(
        self,
        latch_type: SafetyLatchType | str,
        *,
        control: AuthenticatedSafetyControl,
        reason: str,
    ) -> SafetyLatchSnapshot:
        if not isinstance(control, AuthenticatedSafetyControl):
            raise SafetyLatchAuthenticationError(
                "Authenticated safety control is required for reset"
            )
        latch_type = SafetyLatchType(latch_type)
        reason = _validate_reason(reason)
        now = datetime.now(KST)
        try:
            async with self._session() as session:
                record = await self._locked_record(session, latch_type)
                if record.state != SafetyLatchState.TRIPPED.value:
                    raise SafetyLatchError("Only a TRIPPED safety latch can be reset")
                record.state = SafetyLatchState.NORMAL.value
                record.reset_at = now
                record.reset_by = control.operator_name
                record.reset_reason = reason
                record.updated_at = now
                record.version += 1
                session.add(
                    self._audit_record(
                        action="SAFETY_LATCH_RESET",
                        latch_type=latch_type,
                        actor=control.operator_name,
                        reason=reason,
                        state=SafetyLatchState.NORMAL,
                        timestamp=now,
                    )
                )
                await session.flush()
                snapshot = self._snapshot(record)
        except (SafetyLatchAuthenticationError, SafetyLatchError):
            raise
        except Exception as exc:
            raise SafetyLatchUnavailableError(
                "Durable safety latch could not be reset"
            ) from exc
        from backend.alerts.facade import enqueue_operational_alert
        from backend.alerts.alert_models import AlertSeverity
        from backend.config import get_settings

        await enqueue_operational_alert(
            event_type="SAFETY_LATCH_RESET",
            severity=AlertSeverity.WARNING,
            title="Runtime safety latch reset",
            message=f"{latch_type.value} returned to NORMAL state: {reason}",
            trading_mode=str(get_settings().TRADING_MODE),
            entity_type="safety_latch",
            entity_id=latch_type.value,
            dedupe_key=f"safety_latch:{latch_type.value}:reset:{snapshot.version}",
            details={
                "state": SafetyLatchState.NORMAL.value,
                "operator": control.operator_name,
            },
        )
        return snapshot

    @staticmethod
    async def _locked_record(
        session: AsyncSession,
        latch_type: SafetyLatchType,
    ) -> SafetyLatch:
        result = await session.execute(
            select(SafetyLatch)
            .where(SafetyLatch.latch_type == latch_type.value)
            .with_for_update()
        )
        record = result.scalar_one_or_none()
        if record is None:
            raise SafetyLatchUnavailableError(
                f"Durable safety latch is missing: {latch_type.value}"
            )
        if record.state not in {item.value for item in SafetyLatchState}:
            raise SafetyLatchUnavailableError(
                f"Durable safety latch state is invalid: {latch_type.value}"
            )
        return record

    @staticmethod
    def _audit_record(
        *,
        action: str,
        latch_type: SafetyLatchType,
        actor: str,
        reason: str,
        state: SafetyLatchState,
        timestamp: datetime,
    ) -> AuditLog:
        return AuditLog(
            timestamp=timestamp,
            action=action,
            entity_type="safety_latch",
            entity_id=latch_type.value,
            details={
                "actor": actor,
                "reason": mask_string(reason),
                "state": state.value,
            },
        )

    @staticmethod
    def _snapshot(record: SafetyLatch) -> SafetyLatchSnapshot:
        return SafetyLatchSnapshot(
            latch_type=SafetyLatchType(record.latch_type),
            state=SafetyLatchState(record.state),
            reason=record.reason,
            tripped_at=record.tripped_at,
            version=record.version,
        )


async def get_runtime_stop_state() -> tuple[bool, bool]:
    snapshots = await DurableSafetyLatchService().read_all()
    return (
        snapshots[SafetyLatchType.KILL_SWITCH].state is SafetyLatchState.TRIPPED,
        snapshots[SafetyLatchType.EMERGENCY_STOP].state is SafetyLatchState.TRIPPED,
    )
