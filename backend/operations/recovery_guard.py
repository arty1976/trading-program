"""Durable database-restore markers used by the live-order safety gate."""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models import AuditLog, DatabaseRestoreEvent, SafetyLatch
from backend.security.masking import mask_string


KST = ZoneInfo("Asia/Seoul")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SessionProvider = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class RecoveryGuardError(RuntimeError):
    """Base error for durable recovery-guard operations."""


class RecoveryGuardUnavailableError(RecoveryGuardError):
    """Raised when restore state cannot be persisted or read."""


@dataclass(frozen=True)
class DatabaseRestoreSnapshot:
    restore_id: str
    evidence_id: str
    database_backend: str
    backup_sha256: str
    restored_at: datetime
    recorded_by: str


class RecoveryGuardService:
    """Record and read append-only restore completion markers."""

    def __init__(self, session_provider: SessionProvider | None = None) -> None:
        self._session_provider = session_provider

    def _session(self) -> AbstractAsyncContextManager[AsyncSession]:
        if self._session_provider is not None:
            return self._session_provider()
        from backend.db.session import get_session

        return get_session()

    async def record_restore_completed(
        self,
        *,
        evidence_id: str,
        database_backend: str,
        backup_sha256: str,
        recorded_by: str,
        restored_at: datetime | None = None,
    ) -> DatabaseRestoreSnapshot:
        evidence_id = _bounded_required(evidence_id, "evidence_id")
        recorded_by = _bounded_required(recorded_by, "recorded_by")
        database_backend = database_backend.strip().lower()
        if database_backend not in {"sqlite", "postgresql"}:
            raise ValueError("database_backend must be sqlite or postgresql")
        backup_sha256 = backup_sha256.strip().lower()
        if not _SHA256_RE.fullmatch(backup_sha256):
            raise ValueError("backup_sha256 must be a 64-character lowercase hex digest")

        timestamp = _as_kst(restored_at or datetime.now(KST))
        restore_id = f"RESTORE-{uuid4().hex}"
        record = DatabaseRestoreEvent(
            restore_id=restore_id,
            evidence_id=evidence_id,
            database_backend=database_backend,
            backup_sha256=backup_sha256,
            restored_at=timestamp,
            recorded_by=recorded_by,
            details={"fresh_authoritative_reconciliation_required": True},
            created_at=timestamp,
        )
        audit = AuditLog(
            timestamp=timestamp,
            action="DATABASE_RESTORE_COMPLETED",
            entity_type="database_restore",
            entity_id=restore_id,
            details={
                "evidence_id": evidence_id,
                "database_backend": database_backend,
                "recorded_by": recorded_by,
                "fresh_authoritative_reconciliation_required": True,
            },
        )
        try:
            async with self._session() as session:
                latch_result = await session.execute(
                    select(SafetyLatch)
                    .where(SafetyLatch.latch_type == "emergency_stop")
                    .with_for_update()
                )
                latch = latch_result.scalar_one_or_none()
                if latch is None or latch.state not in {"NORMAL", "TRIPPED"}:
                    raise RecoveryGuardUnavailableError(
                        "Durable emergency-stop latch is missing or invalid"
                    )
                latch.state = "TRIPPED"
                latch.tripped_at = timestamp
                latch.tripped_by = recorded_by
                latch.reason = "DATABASE_RESTORE_REQUIRES_FRESH_RECONCILIATION"
                latch.reset_at = None
                latch.reset_by = None
                latch.reset_reason = None
                latch.updated_at = timestamp
                latch.version += 1
                latch_audit = AuditLog(
                    timestamp=timestamp,
                    action="SAFETY_LATCH_TRIPPED",
                    entity_type="safety_latch",
                    entity_id="emergency_stop",
                    details={
                        "actor": recorded_by,
                        "reason": "DATABASE_RESTORE_REQUIRES_FRESH_RECONCILIATION",
                        "state": "TRIPPED",
                        "restore_id": restore_id,
                    },
                )
                session.add_all([record, audit, latch_audit])
                await session.flush()
        except Exception as exc:
            raise RecoveryGuardUnavailableError(
                "Database restore marker could not be persisted"
            ) from exc
        return _snapshot(record)

    async def latest_restore(self) -> DatabaseRestoreSnapshot | None:
        try:
            async with self._session() as session:
                result = await session.execute(
                    select(DatabaseRestoreEvent)
                    .order_by(
                        DatabaseRestoreEvent.restored_at.desc(),
                        DatabaseRestoreEvent.id.desc(),
                    )
                    .limit(1)
                )
                record = result.scalar_one_or_none()
        except Exception as exc:
            raise RecoveryGuardUnavailableError(
                "Database restore marker could not be read"
            ) from exc
        return _snapshot(record) if record is not None else None


def _bounded_required(value: str, field_name: str) -> str:
    safe = mask_string(value).strip()
    if not safe or len(safe) > 100:
        raise ValueError(f"{field_name} is required and must be at most 100 characters")
    return safe


def _snapshot(record: DatabaseRestoreEvent) -> DatabaseRestoreSnapshot:
    return DatabaseRestoreSnapshot(
        restore_id=record.restore_id,
        evidence_id=record.evidence_id,
        database_backend=record.database_backend,
        backup_sha256=record.backup_sha256,
        restored_at=_as_kst(record.restored_at),
        recorded_by=record.recorded_by,
    )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
