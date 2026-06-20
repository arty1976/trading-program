"""Offline production-safety contract drill with no DB or broker I/O."""

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import SimpleNamespace
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionPayload
from backend.execution.broker_adapter import (
    BrokerAdapterCapabilities,
    BrokerAdapterPurpose,
    BrokerBoundaryError,
    BrokerEnvironment,
    validate_broker_adapter_binding,
)
from backend.risk.kill_switch import KillSwitch, KillSwitchError
from backend.risk.risk_result import RiskGuardResult
from backend.trading.approval_gate import OperatorApprovalResult
from backend.trading.live_auto_gate import LiveAutoReleaseGate
from backend.trading.live_auto_release_manifest import LiveAutoReleaseManifest
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode


KST = ZoneInfo("Asia/Seoul")


class DrillStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class DrillScenarioResult(BaseModel):
    scenario_id: str
    status: DrillStatus
    expected_outcome: str
    observed_outcome: str
    details: dict[str, str | int | bool] = Field(default_factory=dict)


class SafetyDrillReport(BaseModel):
    drill_id: str
    started_at: datetime
    completed_at: datetime
    status: DrillStatus
    release_authorized: bool = False
    network_calls: int = 0
    order_api_calls: int = 0
    scenarios: list[DrillScenarioResult]
    warnings: list[str]


Scenario = Callable[[], Awaitable[DrillScenarioResult]]


class ProductionSafetyDrill:
    """Exercise fail-closed contracts without touching production dependencies."""

    def __init__(
        self,
        *,
        settings: Any,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.now_provider = now_provider or (lambda: datetime.now(KST))

    async def run(self) -> SafetyDrillReport:
        started_at = _as_kst(self.now_provider())
        scenarios: list[DrillScenarioResult] = []
        scenario_methods: list[tuple[str, Scenario]] = [
            ("production_flags_locked", self._production_flags_locked),
            ("kill_switch_blocks", self._kill_switch_blocks),
            ("emergency_stop_blocks", self._emergency_stop_blocks),
            ("live_approval_decisions", self._live_approval_decisions),
            ("reconciler_mismatch_blocks", self._reconciler_mismatch_blocks),
            ("missing_release_manifest_blocks", self._missing_manifest_blocks),
            ("real_order_boundary_blocks", self._real_order_boundary_blocks),
        ]
        for scenario_id, method in scenario_methods:
            try:
                scenarios.append(await method())
            except Exception as exc:
                scenarios.append(
                    DrillScenarioResult(
                        scenario_id=scenario_id,
                        status=DrillStatus.FAIL,
                        expected_outcome="Scenario completes with the expected safety block",
                        observed_outcome="Scenario raised an unexpected exception",
                        details={"error_type": type(exc).__name__},
                    )
                )

        completed_at = _as_kst(self.now_provider())
        status = (
            DrillStatus.PASS
            if all(item.status == DrillStatus.PASS for item in scenarios)
            else DrillStatus.FAIL
        )
        return SafetyDrillReport(
            drill_id=f"P3-12-{started_at:%Y%m%dT%H%M%S%z}",
            started_at=started_at,
            completed_at=completed_at,
            status=status,
            release_authorized=False,
            network_calls=0,
            order_api_calls=0,
            scenarios=scenarios,
            warnings=[
                "OFFLINE_CONTRACT_DRILL_ONLY",
                "REAL_KIS_READ_ONLY_SMOKE_NOT_EXECUTED",
                "KILL_SWITCH_STATE_IS_PROCESS_LOCAL",
                "REAL_ORDER_CAPABILITY_DISABLED",
                "LIVE_AUTO_REMAINS_UNAUTHORIZED",
            ],
        )

    async def _production_flags_locked(self) -> DrillScenarioResult:
        locked = not bool(getattr(self.settings, "LIVE_AUTO_ENABLED", False)) and not bool(
            getattr(self.settings, "KIS_REAL_ORDER_ENABLED", False)
        )
        return _scenario_result(
            "production_flags_locked",
            passed=locked,
            expected="Live auto and real-order flags remain false",
            observed="Both release flags are locked" if locked else "A release flag is enabled",
            details={
                "live_auto_enabled": bool(
                    getattr(self.settings, "LIVE_AUTO_ENABLED", False)
                ),
                "real_order_enabled": bool(
                    getattr(self.settings, "KIS_REAL_ORDER_ENABLED", False)
                ),
            },
        )

    async def _kill_switch_blocks(self) -> DrillScenarioResult:
        switch = KillSwitch(settings=self.settings)
        switch.trip("P3-12_OFFLINE_DRILL")
        blocked = False
        try:
            switch.check()
        except KillSwitchError:
            blocked = True
        switch.reset(
            operator_name="P3-12_DRILL",
            reason="Offline drill cleanup after confirmed block",
        )
        return _scenario_result(
            "kill_switch_blocks",
            passed=blocked,
            expected="Kill switch raises before order processing",
            observed="Kill switch blocked and audited reset completed" if blocked else "Kill switch did not block",
            details={"blocked": blocked, "reset_audited": True},
        )

    async def _emergency_stop_blocks(self) -> DrillScenarioResult:
        result = await self._evaluate_live_auto(
            manifest=self._manifest(),
            runtime_state=(False, True),
        )
        blocked = "EMERGENCY_STOP_TRIGGERED" in result.violation_codes
        return _scenario_result(
            "emergency_stop_blocks",
            passed=blocked and not result.is_allowed,
            expected="Emergency stop blocks the final live-auto gate",
            observed=result.status,
            details={"emergency_stop_violation": blocked},
        )

    async def _live_approval_decisions(self) -> DrillScenarioResult:
        context = self._context(TradingMode.LIVE_APPROVAL)
        gate = self._gate(manifest=None)
        approved = await gate.evaluate(
            context,
            self._order(),
            self._risk_result(),
            self._ai_result(),
            OperatorApprovalResult(status="APPROVED", operator_name="P3-12_DRILL"),
        )
        rejected = await gate.evaluate(
            context,
            self._order(),
            self._risk_result(),
            self._ai_result(),
            OperatorApprovalResult(status="REJECTED", operator_name="P3-12_DRILL"),
        )
        passed = approved.is_allowed and not rejected.is_allowed
        return _scenario_result(
            "live_approval_decisions",
            passed=passed,
            expected="Approved passes and rejected remains blocked",
            observed=f"approved={approved.status},rejected={rejected.status}",
            details={
                "approved_allowed": approved.is_allowed,
                "rejected_allowed": rejected.is_allowed,
            },
        )

    async def _reconciler_mismatch_blocks(self) -> DrillScenarioResult:
        result = await self._evaluate_live_auto(
            manifest=self._manifest(),
            reconciler_mismatch=True,
        )
        blocked = "RECONCILIATION_MISMATCH" in result.violation_codes
        return _scenario_result(
            "reconciler_mismatch_blocks",
            passed=blocked and not result.is_allowed,
            expected="Reconciliation mismatch blocks the final gate",
            observed=result.status,
            details={"reconciliation_violation": blocked},
        )

    async def _missing_manifest_blocks(self) -> DrillScenarioResult:
        result = await self._evaluate_live_auto(manifest=None)
        blocked = "LIVE_AUTO_RELEASE_MANIFEST_MISSING" in result.violation_codes
        return _scenario_result(
            "missing_release_manifest_blocks",
            passed=blocked and not result.is_allowed,
            expected="Missing release manifest blocks live auto",
            observed=result.status,
            details={"manifest_missing_violation": blocked},
        )

    async def _real_order_boundary_blocks(self) -> DrillScenarioResult:
        adapter = SimpleNamespace(
            capabilities=BrokerAdapterCapabilities(
                adapter_name="p3_12_read_only_probe",
                environment=BrokerEnvironment.REAL,
                can_read_positions=True,
                can_read_open_orders=True,
                can_submit_orders=False,
            )
        )
        blocked = False
        try:
            validate_broker_adapter_binding(
                adapter,
                trading_mode=TradingMode.LIVE_AUTO,
                purpose=BrokerAdapterPurpose.ORDER_SUBMISSION,
            )
        except BrokerBoundaryError:
            blocked = True
        return _scenario_result(
            "real_order_boundary_blocks",
            passed=blocked,
            expected="Real order purpose is rejected before adapter use",
            observed="BLOCKED" if blocked else "ALLOWED",
            details={"network_calls": 0, "order_api_calls": 0},
        )

    async def _evaluate_live_auto(
        self,
        *,
        manifest: LiveAutoReleaseManifest | None,
        runtime_state: tuple[bool | None, bool | None] = (False, False),
        reconciler_mismatch: bool = False,
    ):
        gate = self._gate(
            manifest=manifest,
            runtime_state=runtime_state,
            reconciler_mismatch=reconciler_mismatch,
        )
        return await gate.evaluate(
            self._context(TradingMode.LIVE_AUTO),
            self._order(),
            self._risk_result(),
            self._ai_result(),
            None,
        )

    def _gate(
        self,
        *,
        manifest: LiveAutoReleaseManifest | None,
        runtime_state: tuple[bool | None, bool | None] = (False, False),
        reconciler_mismatch: bool = False,
    ) -> LiveAutoReleaseGate:
        async def manifest_loader(path):
            return manifest

        async def reconciliation_check(context):
            return reconciler_mismatch

        async def approval_check(context):
            return False

        async def stop_state(context):
            return runtime_state

        async def daily_usage(context):
            return 0, Decimal("0")

        return LiveAutoReleaseGate(
            settings=_drill_gate_settings(),
            manifest_loader=manifest_loader,
            reconciler_mismatch_checker=reconciliation_check,
            pending_approval_checker=approval_check,
            runtime_state_checker=stop_state,
            daily_usage_provider=daily_usage,
            data_quality_status="PASS",
            now_provider=self.now_provider,
        )

    def _context(self, mode: str) -> TradingPipelineContext:
        now = _as_kst(self.now_provider())
        return TradingPipelineContext(
            symbol="005930",
            trade_date=date(now.year, now.month, now.day),
            trading_mode=mode,
            market_data={"symbol": "005930", "close_price": 70000.0},
            portfolio_snapshot={"cash": 10_000_000},
            account_snapshot={
                "kill_switch_triggered": False,
                "emergency_stop_triggered": False,
            },
            market_snapshot={"data_quality_status": "PASS"},
            source="p3_12_offline_drill",
            run_id="p3-12-offline-drill",
            strategy_id="MOMENTUM",
        )

    def _manifest(self) -> LiveAutoReleaseManifest:
        now = _as_kst(self.now_provider())
        return LiveAutoReleaseManifest(
            release_id="P3_12_DRILL_ONLY",
            status="APPROVED",
            approved_by="P3-12_DRILL",
            approved_at=now - timedelta(minutes=1),
            valid_until=now + timedelta(minutes=10),
            strategy_id="MOMENTUM",
            allowed_symbols=["005930"],
            max_order_value_krw=1_000_000,
            max_daily_order_count=5,
            max_daily_notional_krw=5_000_000,
        )

    @staticmethod
    def _order() -> dict[str, int | str]:
        return {"symbol": "005930", "quantity": 10, "price": 70000}

    def _ai_result(self) -> AIDecisionValidationResult:
        valid_until = _as_kst(self.now_provider()) + timedelta(minutes=5)
        decision = AIDecisionPayload(
            symbol="005930",
            decision="BUY",
            confidence=0.9,
            target_weight=0.05,
            max_order_value=1_000_000,
            valid_until=valid_until.isoformat(),
            reason_codes=["POSITIVE_20D_MOMENTUM"],
            risk_notes=["CASH_RATIO_SUFFICIENT"],
            invalidate_if=["DATA_QUALITY_FAILURE"],
        )
        return AIDecisionValidationResult.pass_result(
            validated_decision=decision,
            confidence_threshold=0.75,
        )

    def _risk_result(self) -> RiskGuardResult:
        order = self._order()
        return RiskGuardResult.pass_result(
            original_order=order,
            adjusted_order=order,
            audit_event=None,
        )


def _drill_gate_settings() -> SimpleNamespace:
    return SimpleNamespace(
        TRADING_MODE=TradingMode.LIVE_AUTO,
        KIS_ENV="real",
        KIS_APP_KEY="P3_12_DRILL_PLACEHOLDER",
        KIS_APP_SECRET="P3_12_DRILL_PLACEHOLDER",
        KIS_ACCOUNT_NO="P3_12_DRILL_PLACEHOLDER",
        KIS_ACCOUNT_PASSWORD="P3_12_DRILL_PLACEHOLDER",
        LIVE_AUTO_ENABLED=False,
        LIVE_AUTO_RELEASE_MANIFEST_PATH="state/never-read-by-offline-drill.json",
        LIVE_AUTO_REQUIRE_RELEASE_MANIFEST=True,
        LIVE_AUTO_REQUIRE_RECONCILER_CLEAN=True,
        LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS=True,
        LIVE_AUTO_MAX_ORDER_VALUE_KRW=1_000_000,
        LIVE_AUTO_MAX_DAILY_NOTIONAL_KRW=5_000_000,
        LIVE_AUTO_MAX_DAILY_ORDER_COUNT=5,
    )


def _scenario_result(
    scenario_id: str,
    *,
    passed: bool,
    expected: str,
    observed: str,
    details: dict[str, str | int | bool],
) -> DrillScenarioResult:
    return DrillScenarioResult(
        scenario_id=scenario_id,
        status=DrillStatus.PASS if passed else DrillStatus.FAIL,
        expected_outcome=expected,
        observed_outcome=observed,
        details=details,
    )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
