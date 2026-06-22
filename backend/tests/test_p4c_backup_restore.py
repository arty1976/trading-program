from __future__ import annotations

import json
import sqlite3
from contextlib import asynccontextmanager
from contextlib import closing
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.db.base import Base
from backend.db.models import AuditLog, ReconciliationCheckpoint, SafetyLatch
from backend.execution.reconciliation_evidence import (
    ReconciliationCheckpointStatus,
    has_pending_post_restore_reconciliation,
    has_unresolved_reconciliation_evidence,
)
from backend.operations.backup_restore import (
    BackupVerificationError,
    create_verified_backup,
    load_verified_evidence,
)
from backend.operations.recovery_guard import RecoveryGuardService
from backend.trading.trading_modes import TradingMode


KST = ZoneInfo("Asia/Seoul")


def test_sqlite_backup_is_integrity_checked_and_restored_in_isolation(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    evidence = tmp_path / "backup-evidence.json"
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(64))")
        connection.execute(
            "INSERT INTO alembic_version(version_num) VALUES (?)",
            ("009_database_restore_events",),
        )
        connection.execute("CREATE TABLE positions (id INTEGER PRIMARY KEY, symbol TEXT)")
        connection.executemany(
            "INSERT INTO positions(symbol) VALUES (?)",
            [("005930",), ("000660",)],
        )
        connection.execute(
            "CREATE TABLE alert_outbox ("
            "id INTEGER PRIMARY KEY, alert_id TEXT UNIQUE, status TEXT, message TEXT)"
        )
        connection.execute(
            "INSERT INTO alert_outbox(alert_id, status, message) VALUES (?, ?, ?)",
            ("ALT-P4C-PRESERVE", "PENDING", "preserve across restore"),
        )
        connection.commit()

    report = create_verified_backup(
        database_url=f"sqlite+aiosqlite:///{source.as_posix()}",
        backup_path=backup,
        evidence_path=evidence,
    )

    assert report.status == "PASS"
    assert report.restore_dry_run_verified is True
    assert report.temporary_restore_cleaned is True
    assert report.release_authorized is False
    assert report.network_calls == 0
    assert report.order_api_calls == 0
    assert report.source_snapshot == report.restored_snapshot
    assert report.source_snapshot.row_counts["positions"] == 2
    assert report.source_snapshot.row_counts["alert_outbox"] == 1
    assert report.source_snapshot.alembic_revision == "009_database_restore_events"
    assert backup.is_file()
    assert evidence.is_file()
    assert not list(tmp_path.glob(".*.restore-*.db"))
    assert load_verified_evidence(evidence).backup_sha256 == report.backup_sha256
    assert json.loads(evidence.read_text(encoding="utf-8"))["status"] == "PASS"
    with closing(sqlite3.connect(backup)) as restored_connection:
        restored_alert = restored_connection.execute(
            "SELECT alert_id, status, message FROM alert_outbox"
        ).fetchone()
    assert restored_alert == (
        "ALT-P4C-PRESERVE",
        "PENDING",
        "preserve across restore",
    )


def test_backup_evidence_detects_artifact_tampering(tmp_path):
    source = tmp_path / "source.db"
    backup = tmp_path / "backup.db"
    evidence = tmp_path / "evidence.json"
    with closing(sqlite3.connect(source)) as connection:
        connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY)")
        connection.commit()
    create_verified_backup(
        database_url=f"sqlite+aiosqlite:///{source.as_posix()}",
        backup_path=backup,
        evidence_path=evidence,
    )
    with backup.open("ab") as handle:
        handle.write(b"tampered")

    with pytest.raises(BackupVerificationError, match="SHA-256"):
        load_verified_evidence(evidence)


def test_backup_refuses_overwrite_and_in_memory_sqlite(tmp_path):
    backup = tmp_path / "backup.db"
    evidence = tmp_path / "evidence.json"
    backup.write_bytes(b"existing")
    with pytest.raises(BackupVerificationError, match="must not already exist"):
        create_verified_backup(
            database_url="sqlite+aiosqlite:///:memory:",
            backup_path=backup,
            evidence_path=evidence,
        )


@pytest.mark.asyncio
async def test_restore_marker_requires_later_authoritative_clean_reconciliation(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'guard.db'}")
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    @asynccontextmanager
    async def sessions():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    now = datetime(2026, 6, 22, 19, 0, tzinfo=KST)
    async with sessions() as session:
        session.add(_clean_checkpoint("before-restore", now - timedelta(seconds=10)))

    service = RecoveryGuardService(sessions)
    marker = await service.record_restore_completed(
        evidence_id="P4C-test-evidence",
        database_backend="sqlite",
        backup_sha256="a" * 64,
        recorded_by="operator-a",
        restored_at=now,
    )
    settings = SimpleNamespace(LIVE_AUTO_RECONCILIATION_MAX_AGE_SECONDS=300)

    assert marker.recorded_by == "operator-a"
    assert await has_pending_post_restore_reconciliation(session_provider=sessions)
    assert await has_unresolved_reconciliation_evidence(
        settings=settings,
        now=now + timedelta(seconds=20),
        session_provider=sessions,
    )

    async with sessions() as session:
        session.add(_clean_checkpoint("after-restore", now + timedelta(seconds=5)))

    assert not await has_pending_post_restore_reconciliation(session_provider=sessions)
    assert not await has_unresolved_reconciliation_evidence(
        settings=settings,
        now=now + timedelta(seconds=20),
        session_provider=sessions,
    )
    async with sessions() as session:
        latch = (
            await session.execute(
                select(SafetyLatch).where(SafetyLatch.latch_type == "emergency_stop")
            )
        ).scalar_one()
        assert latch.state == "TRIPPED"
        assert latch.reason == "DATABASE_RESTORE_REQUIRES_FRESH_RECONCILIATION"
        audits = list(
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "DATABASE_RESTORE_COMPLETED"
                    )
                )
            ).scalars()
        )
    assert len(audits) == 1
    assert audits[0].details["fresh_authoritative_reconciliation_required"] is True
    await engine.dispose()


@pytest.mark.asyncio
async def test_restore_marker_rejects_unverifiable_digest(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'invalid.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def sessions():
        async with factory() as session:
            yield session
            await session.commit()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    with pytest.raises(ValueError, match="backup_sha256"):
        await RecoveryGuardService(sessions).record_restore_completed(
            evidence_id="P4C-invalid",
            database_backend="sqlite",
            backup_sha256="not-a-digest",
            recorded_by="operator-a",
        )
    await engine.dispose()


def _clean_checkpoint(checkpoint_id: str, completed_at: datetime):
    return ReconciliationCheckpoint(
        checkpoint_id=checkpoint_id,
        status=ReconciliationCheckpointStatus.CLEAN,
        is_authoritative=True,
        trading_mode=TradingMode.LIVE_AUTO,
        broker_environment="real",
        broker_name="KIS",
        started_at=completed_at - timedelta(seconds=1),
        completed_at=completed_at,
        valid_until=completed_at + timedelta(seconds=300),
        mismatched_symbol_count=0,
        mismatched_order_count=0,
        reason_code="RECONCILIATION_CLEAN",
        details={},
    )
