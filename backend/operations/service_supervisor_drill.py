"""Offline P4C restart and service-supervision contract drill."""

from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from backend.db.base import Base
from backend.db.models import SafetyLatch
from backend.execution.reconciliation_evidence import (
    has_pending_post_restore_reconciliation,
)
from backend.operations.recovery_guard import RecoveryGuardService
from backend.risk.safety_latch import (
    DurableSafetyLatchService,
    SafetyLatchState,
    SafetyLatchType,
)


KST = ZoneInfo("Asia/Seoul")


class SupervisorDrillStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class SupervisorScenarioResult(BaseModel):
    scenario_id: str
    status: SupervisorDrillStatus
    expected_outcome: str
    observed_outcome: str
    details: dict[str, str | int | bool] = Field(default_factory=dict)


class AlertWorkerSupervisorPolicy(BaseModel):
    execution_model: str = "one-shot"
    interval_seconds: int = 60
    overlap_policy: str = "FORBID"
    max_batch_size: int = 100
    command: list[str] = Field(
        default_factory=lambda: [
            "python",
            "-m",
            "backend.manage_alerts",
            "--process-once",
            "--confirm-real-telegram",
            "--limit",
            "100",
        ]
    )


class ServiceSupervisorDrillReport(BaseModel):
    drill_id: str
    started_at: datetime
    completed_at: datetime
    status: SupervisorDrillStatus
    release_authorized: bool = False
    network_calls: int = 0
    order_api_calls: int = 0
    service_manager_actions: int = 0
    alert_worker_policy: AlertWorkerSupervisorPolicy
    scenarios: list[SupervisorScenarioResult]
    warnings: list[str]


class ServiceSupervisorDrill:
    """Prove restart persistence using an isolated local DB and no external I/O."""

    def __init__(
        self,
        *,
        settings: Any,
        now_provider: Callable[[], datetime] | None = None,
        temporary_root: str | Path | None = None,
    ) -> None:
        self.settings = settings
        self.now_provider = now_provider or (lambda: datetime.now(KST))
        self.temporary_root = Path(temporary_root) if temporary_root else None
        self.policy = AlertWorkerSupervisorPolicy()

    async def run(self) -> ServiceSupervisorDrillReport:
        started_at = _as_kst(self.now_provider())
        scenarios = [
            self._production_flags_locked(),
            self._alert_worker_policy_is_safe(),
        ]
        scenarios.extend(await self._restart_persistence_scenarios())
        completed_at = _as_kst(self.now_provider())
        status = (
            SupervisorDrillStatus.PASS
            if all(item.status == SupervisorDrillStatus.PASS for item in scenarios)
            else SupervisorDrillStatus.FAIL
        )
        return ServiceSupervisorDrillReport(
            drill_id=f"P4C-{started_at:%Y%m%dT%H%M%S%z}",
            started_at=started_at,
            completed_at=completed_at,
            status=status,
            release_authorized=False,
            network_calls=0,
            order_api_calls=0,
            service_manager_actions=0,
            alert_worker_policy=self.policy,
            scenarios=scenarios,
            warnings=[
                "OFFLINE_ISOLATED_DATABASE_DRILL_ONLY",
                "NO_REAL_SERVICE_MANAGER_ACTIONS",
                "NO_REAL_TELEGRAM_DELIVERY",
                "LIVE_AUTO_REMAINS_UNAUTHORIZED",
            ],
        )

    def _production_flags_locked(self) -> SupervisorScenarioResult:
        locked = not bool(getattr(self.settings, "LIVE_AUTO_ENABLED", False)) and not bool(
            getattr(self.settings, "KIS_REAL_ORDER_ENABLED", False)
        )
        return _scenario(
            "production_flags_locked",
            passed=locked,
            expected="Live auto and real-order flags remain false",
            observed="LOCKED" if locked else "UNSAFE_FLAG_ENABLED",
            details={
                "live_auto_enabled": bool(
                    getattr(self.settings, "LIVE_AUTO_ENABLED", False)
                ),
                "real_order_enabled": bool(
                    getattr(self.settings, "KIS_REAL_ORDER_ENABLED", False)
                ),
            },
        )

    def _alert_worker_policy_is_safe(self) -> SupervisorScenarioResult:
        command = self.policy.command
        safe = bool(
            self.policy.execution_model == "one-shot"
            and 30 <= self.policy.interval_seconds <= 300
            and self.policy.overlap_policy == "FORBID"
            and "--process-once" in command
            and "--confirm-real-telegram" in command
        )
        return _scenario(
            "alert_worker_one_shot_policy",
            passed=safe,
            expected="One-shot worker runs every 60s with overlapping runs forbidden",
            observed="POLICY_VALID" if safe else "POLICY_INVALID",
            details={
                "interval_seconds": self.policy.interval_seconds,
                "max_batch_size": self.policy.max_batch_size,
                "overlap_forbidden": self.policy.overlap_policy == "FORBID",
            },
        )

    async def _restart_persistence_scenarios(self) -> list[SupervisorScenarioResult]:
        with tempfile.TemporaryDirectory(
            prefix="quant-p4c-supervisor-",
            dir=self.temporary_root,
        ) as directory:
            database_path = Path(directory) / "restart-drill.db"
            url = f"sqlite+aiosqlite:///{database_path.as_posix()}"
            engine = create_async_engine(url)
            factory = async_sessionmaker(
                engine,
                class_=AsyncSession,
                expire_on_commit=False,
            )
            provider = _session_provider(factory)
            async with engine.begin() as connection:
                await connection.run_sync(Base.metadata.create_all)
            async with provider() as session:
                result = await session.execute(
                    select(SafetyLatch).where(
                        SafetyLatch.latch_type == SafetyLatchType.EMERGENCY_STOP.value
                    )
                )
                latch = result.scalar_one()
                latch.state = SafetyLatchState.TRIPPED.value
                latch.reason = "P4C_SUPERVISOR_RESTART_DRILL"
                latch.tripped_by = "P4C_DRILL"
                latch.tripped_at = _as_kst(self.now_provider())
                latch.version += 1
            await RecoveryGuardService(provider).record_restore_completed(
                evidence_id="P4C-SUPERVISOR-DRILL",
                database_backend="sqlite",
                backup_sha256="d" * 64,
                recorded_by="P4C_DRILL",
                restored_at=_as_kst(self.now_provider()),
            )
            await engine.dispose()

            restarted_engine = create_async_engine(url)
            restarted_factory = async_sessionmaker(
                restarted_engine,
                class_=AsyncSession,
                expire_on_commit=False,
            )
            restarted_provider = _session_provider(restarted_factory)
            snapshots = await DurableSafetyLatchService(restarted_provider).read_all()
            restore_pending = await has_pending_post_restore_reconciliation(
                session_provider=restarted_provider
            )
            await restarted_engine.dispose()

            latch_persisted = (
                snapshots[SafetyLatchType.EMERGENCY_STOP].state
                is SafetyLatchState.TRIPPED
            )
            return [
                _scenario(
                    "durable_latch_survives_restart",
                    passed=latch_persisted,
                    expected="Emergency-stop latch remains TRIPPED after engine restart",
                    observed="TRIPPED" if latch_persisted else "NOT_TRIPPED",
                    details={"restart_simulated": True, "network_calls": 0},
                ),
                _scenario(
                    "restore_guard_survives_restart",
                    passed=restore_pending,
                    expected="Restore marker still requires fresh reconciliation after restart",
                    observed=(
                        "RECONCILIATION_REQUIRED"
                        if restore_pending
                        else "GUARD_CLEARED_UNEXPECTEDLY"
                    ),
                    details={"restart_simulated": True, "order_api_calls": 0},
                ),
            ]


def _session_provider(factory):
    @asynccontextmanager
    async def provider():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    return provider


def _scenario(
    scenario_id: str,
    *,
    passed: bool,
    expected: str,
    observed: str,
    details: dict[str, str | int | bool],
) -> SupervisorScenarioResult:
    return SupervisorScenarioResult(
        scenario_id=scenario_id,
        status=(SupervisorDrillStatus.PASS if passed else SupervisorDrillStatus.FAIL),
        expected_outcome=expected,
        observed_outcome=observed,
        details=details,
    )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
