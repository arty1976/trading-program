from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field
from sqlalchemy import select

from backend.ai.validation_result import AIDecisionValidationResult
from backend.db.models.trade import OperatorApproval, Order
from backend.db.session import get_session
from backend.logging.audit_events import AuditEvent
from backend.logging_utils import get_logger
from backend.execution.reconciliation_evidence import (
    has_unresolved_reconciliation_evidence,
)
from backend.risk.risk_result import RiskGuardResult
from backend.trading.approval_gate import OperatorApprovalResult
from backend.trading.live_auto_release_manifest import (
    LiveAutoManifestError,
    LiveAutoReleaseManifest,
    load_live_auto_release_manifest,
)
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


class LiveAutoGateStatus(StrEnum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"


class LiveAutoGateResult(BaseModel):
    status: Literal["PASS", "BLOCKED"]
    is_allowed: bool
    reason: str
    violation_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    release_id: str | None = None
    audit_event: AuditEvent | None = None


ManifestLoader = Callable[[str | None], Awaitable[LiveAutoReleaseManifest | None]]
BooleanContextCheck = Callable[[TradingPipelineContext], Awaitable[bool]]
RuntimeStateCheck = Callable[
    [TradingPipelineContext], Awaitable[tuple[bool | None, bool | None]]
]
DailyUsageProvider = Callable[
    [TradingPipelineContext], Awaitable[tuple[int, Decimal]]
]


class LiveAutoReleaseGate:
    """Final fail-closed interlock immediately before OMS submission."""

    def __init__(
        self,
        *,
        settings: Any | None = None,
        manifest_loader: ManifestLoader = load_live_auto_release_manifest,
        reconciler_mismatch_checker: BooleanContextCheck | None = None,
        pending_approval_checker: BooleanContextCheck | None = None,
        runtime_state_checker: RuntimeStateCheck | None = None,
        daily_usage_provider: DailyUsageProvider | None = None,
        data_quality_status: str | None = None,
        now_provider: Callable[[], datetime] | None = None,
    ) -> None:
        if settings is None:
            from backend.config import get_settings

            settings = get_settings()
        self.settings = settings
        self.manifest_loader = manifest_loader
        if reconciler_mismatch_checker is None:
            async def persisted_reconciliation_check(
                context: TradingPipelineContext,
            ) -> bool:
                return await has_unresolved_reconciliation_mismatch(
                    context,
                    settings=self.settings,
                )

            self.reconciler_mismatch_checker = persisted_reconciliation_check
        else:
            self.reconciler_mismatch_checker = reconciler_mismatch_checker
        self.pending_approval_checker = (
            pending_approval_checker or has_pending_or_expired_operator_approvals
        )
        self.runtime_state_checker = runtime_state_checker or get_runtime_stop_state
        self.daily_usage_provider = daily_usage_provider or get_daily_order_usage
        self.data_quality_status = data_quality_status
        self.now_provider = now_provider or (lambda: datetime.now(KST))

    async def evaluate(
        self,
        context: TradingPipelineContext,
        candidate_order: Any,
        risk_result: RiskGuardResult,
        ai_validation_result: AIDecisionValidationResult,
        approval_result: OperatorApprovalResult | None = None,
    ) -> LiveAutoGateResult:
        mode = str(context.trading_mode)
        if mode in {
            TradingMode.DRY_RUN,
            TradingMode.PAPER_TRADING,
            TradingMode.KIS_VIRTUAL,
        }:
            return self._pass(
                context,
                reason="Simulated mode passed the recorded release interlock",
                warnings=["SIMULATED_LIVE_AUTO_RELEASE_CHECK"],
            )

        if mode == TradingMode.LIVE_APPROVAL:
            if approval_result is not None and approval_result.status == "APPROVED":
                return self._pass(
                    context,
                    reason="Manual operator approval remains the live_approval barrier",
                )
            return self._blocked(
                context,
                ["MANUAL_OPERATOR_APPROVAL_REQUIRED"],
                reason="live_approval requires an approved operator decision",
            )

        if mode != TradingMode.LIVE_AUTO:
            return self._blocked(
                context,
                ["UNKNOWN_TRADING_MODE"],
                reason="Unknown trading mode is blocked",
            )

        violations: list[str] = []
        release_id: str | None = None
        now = _as_kst(self.now_provider())

        if not bool(getattr(self.settings, "LIVE_AUTO_ENABLED", False)):
            violations.append("LIVE_AUTO_DISABLED")
        if not bool(
            getattr(self.settings, "LIVE_AUTO_REQUIRE_RELEASE_MANIFEST", True)
        ):
            violations.append("RELEASE_MANIFEST_REQUIREMENT_DISABLED")
        if not bool(
            getattr(self.settings, "LIVE_AUTO_REQUIRE_RECONCILER_CLEAN", True)
        ):
            violations.append("RECONCILER_REQUIREMENT_DISABLED")
        if not bool(
            getattr(self.settings, "LIVE_AUTO_REQUIRE_NO_PENDING_APPROVALS", True)
        ):
            violations.append("APPROVAL_REQUIREMENT_DISABLED")

        data_quality_status = self.data_quality_status or context.market_snapshot.get(
            "data_quality_status"
        )
        if data_quality_status != "PASS":
            violations.append(
                "DATA_QUALITY_STATUS_UNKNOWN"
                if data_quality_status is None
                else f"DATA_QUALITY_{data_quality_status}_BLOCKED"
            )
        if ai_validation_result.status != "PASS" or not ai_validation_result.is_allowed:
            violations.append(f"AI_VALIDATOR_{ai_validation_result.status}_BLOCKED")
        if risk_result.status != "PASS" or not risk_result.is_allowed:
            violations.append(f"RISK_GUARD_{risk_result.status}_BLOCKED")

        if not self._broker_environment_is_real_ready():
            violations.append("BROKER_ENV_NOT_REAL_READY")

        try:
            kill_switch_triggered, emergency_stop_triggered = (
                await self.runtime_state_checker(context)
            )
            if kill_switch_triggered is None or emergency_stop_triggered is None:
                violations.append("RUNTIME_SAFETY_STATE_UNKNOWN")
            else:
                if kill_switch_triggered:
                    violations.append("KILL_SWITCH_TRIGGERED")
                if emergency_stop_triggered:
                    violations.append("EMERGENCY_STOP_TRIGGERED")
        except Exception:
            violations.append("RUNTIME_SAFETY_STATE_UNKNOWN")

        manifest: LiveAutoReleaseManifest | None = None
        try:
            manifest = await self.manifest_loader(
                getattr(self.settings, "LIVE_AUTO_RELEASE_MANIFEST_PATH", None)
            )
        except LiveAutoManifestError:
            violations.append("LIVE_AUTO_RELEASE_MANIFEST_INVALID")
        except Exception:
            violations.append("LIVE_AUTO_RELEASE_MANIFEST_UNKNOWN")

        order_value = _candidate_order_value(candidate_order)
        if order_value is None:
            violations.append("ORDER_VALUE_UNKNOWN")

        if manifest is None:
            if not any(code.startswith("LIVE_AUTO_RELEASE_MANIFEST_") for code in violations):
                violations.append("LIVE_AUTO_RELEASE_MANIFEST_MISSING")
        else:
            release_id = manifest.release_id
            violations.extend(
                self._validate_manifest(
                    manifest,
                    context=context,
                    order_value=order_value,
                    now=now,
                )
            )

        try:
            if await self.reconciler_mismatch_checker(context):
                violations.append("RECONCILIATION_MISMATCH")
        except Exception:
            violations.append("RECONCILIATION_STATUS_UNKNOWN")

        try:
            if await self.pending_approval_checker(context):
                violations.append("UNRESOLVED_OPERATOR_APPROVALS")
        except Exception:
            violations.append("OPERATOR_APPROVAL_STATUS_UNKNOWN")

        if manifest is not None:
            try:
                daily_count, daily_notional = await self.daily_usage_provider(context)
                max_count = min(
                    manifest.max_daily_order_count,
                    int(self.settings.LIVE_AUTO_MAX_DAILY_ORDER_COUNT),
                )
                max_notional = min(
                    Decimal(manifest.max_daily_notional_krw),
                    Decimal(self.settings.LIVE_AUTO_MAX_DAILY_NOTIONAL_KRW),
                )
                if daily_count >= max_count:
                    violations.append("DAILY_ORDER_COUNT_LIMIT")
                if daily_notional + (order_value or Decimal("0")) > max_notional:
                    violations.append("DAILY_NOTIONAL_LIMIT")
            except Exception:
                violations.append("DAILY_USAGE_UNKNOWN")

        violations = list(dict.fromkeys(violations))
        if violations:
            logger.warning("Live auto release blocked: %s", ",".join(violations))
            result = self._blocked(
                context,
                violations,
                reason="Live auto release conditions were not satisfied",
                release_id=release_id,
            )
            from backend.alerts.facade import enqueue_operational_alert

            critical_codes = {
                "KILL_SWITCH_TRIGGERED",
                "EMERGENCY_STOP_TRIGGERED",
                "RECONCILIATION_MISMATCH",
                "RECONCILIATION_STATUS_UNKNOWN",
            }
            severity = (
                "CRITICAL"
                if critical_codes.intersection(violations)
                else "WARNING"
            )
            await enqueue_operational_alert(
                event_type="LIVE_AUTO_RELEASE_GATE_BLOCKED",
                severity=severity,
                title="Live auto release gate blocked",
                message="Live auto release conditions were not satisfied",
                symbol=context.symbol,
                trading_mode=str(context.trading_mode),
                run_id=context.run_id,
                strategy_id=context.strategy_id,
                entity_type="live_auto_gate",
                entity_id=release_id or context.run_id,
                dedupe_key=f"live_auto_gate:{context.symbol}:{severity}",
                details={"violation_codes": violations},
                require_persistence_in_live=True,
            )
            return result
        return self._pass(
            context,
            reason="All live auto release conditions passed",
            release_id=release_id,
        )

    def _validate_manifest(
        self,
        manifest: LiveAutoReleaseManifest,
        *,
        context: TradingPipelineContext,
        order_value: Decimal | None,
        now: datetime,
    ) -> list[str]:
        violations: list[str] = []
        if manifest.status == "REVOKED":
            violations.append("LIVE_AUTO_RELEASE_MANIFEST_REVOKED")
        elif manifest.status == "EXPIRED" or _as_kst(manifest.valid_until) <= now:
            violations.append("LIVE_AUTO_RELEASE_MANIFEST_EXPIRED")
        elif manifest.status != "APPROVED":
            violations.append("LIVE_AUTO_RELEASE_MANIFEST_INVALID")
        if manifest.strategy_id != context.strategy_id:
            violations.append("RELEASE_STRATEGY_MISMATCH")
        if (
            manifest.allowed_symbols is not None
            and context.symbol not in manifest.allowed_symbols
        ):
            violations.append("RELEASE_SYMBOL_NOT_ALLOWED")
        if order_value is not None:
            max_order_value = min(
                Decimal(manifest.max_order_value_krw),
                Decimal(self.settings.LIVE_AUTO_MAX_ORDER_VALUE_KRW),
            )
            if order_value > max_order_value:
                violations.append("RELEASE_ORDER_VALUE_LIMIT")
        if not manifest.requires_reconciler_clean:
            violations.append("MANIFEST_RECONCILER_REQUIREMENT_DISABLED")
        if not manifest.requires_no_pending_approvals:
            violations.append("MANIFEST_APPROVAL_REQUIREMENT_DISABLED")
        return violations

    def _broker_environment_is_real_ready(self) -> bool:
        return bool(
            getattr(self.settings, "TRADING_MODE", None) == TradingMode.LIVE_AUTO
            and getattr(self.settings, "KIS_ENV", None) == "real"
            and getattr(self.settings, "KIS_APP_KEY", None)
            and getattr(self.settings, "KIS_APP_SECRET", None)
            and getattr(self.settings, "KIS_ACCOUNT_NO", None)
            and getattr(self.settings, "KIS_ACCOUNT_PASSWORD", None)
        )

    @staticmethod
    def _pass(
        context: TradingPipelineContext,
        *,
        reason: str,
        warnings: list[str] | None = None,
        release_id: str | None = None,
    ) -> LiveAutoGateResult:
        event = _audit_event(
            context,
            event_type="LIVE_AUTO_RELEASE_GATE_PASS",
            status="PASS",
            reason=(
                f"{reason}; release_id={release_id}" if release_id else reason
            ),
            warnings=warnings or [],
        )
        return LiveAutoGateResult(
            status=LiveAutoGateStatus.PASS,
            is_allowed=True,
            reason=reason,
            warnings=warnings or [],
            release_id=release_id,
            audit_event=event,
        )

    @staticmethod
    def _blocked(
        context: TradingPipelineContext,
        violations: list[str],
        *,
        reason: str,
        release_id: str | None = None,
    ) -> LiveAutoGateResult:
        event_type = "LIVE_AUTO_RELEASE_GATE_BLOCKED"
        if "LIVE_AUTO_RELEASE_MANIFEST_INVALID" in violations:
            event_type = "LIVE_AUTO_RELEASE_MANIFEST_INVALID"
        elif "LIVE_AUTO_RELEASE_MANIFEST_EXPIRED" in violations:
            event_type = "LIVE_AUTO_RELEASE_MANIFEST_EXPIRED"
        elif "LIVE_AUTO_RELEASE_MANIFEST_REVOKED" in violations:
            event_type = "LIVE_AUTO_RELEASE_MANIFEST_REVOKED"
        event = _audit_event(
            context,
            event_type=event_type,
            status="BLOCKED",
            reason=(
                f"{reason}: {','.join(violations)}"
                + (f"; release_id={release_id}" if release_id else "")
            ),
            warnings=[],
            blocked_stage="LIVE_AUTO_RELEASE_GATE_BLOCKED",
        )
        return LiveAutoGateResult(
            status=LiveAutoGateStatus.BLOCKED,
            is_allowed=False,
            reason=reason,
            violation_codes=violations,
            release_id=release_id,
            audit_event=event,
        )


async def has_unresolved_reconciliation_mismatch(
    context: TradingPipelineContext,
    *,
    settings: Any | None = None,
) -> bool:
    """Require the latest real-broker reconciliation evidence to be fresh and clean."""
    if settings is None:
        from backend.config import get_settings

        settings = get_settings()
    return await has_unresolved_reconciliation_evidence(settings=settings)


async def has_pending_or_expired_operator_approvals(
    context: TradingPipelineContext,
) -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(OperatorApproval.id)
            .where(
                OperatorApproval.symbol == context.symbol,
                OperatorApproval.status.in_(("PENDING", "EXPIRED")),
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None


async def get_runtime_stop_state(
    context: TradingPipelineContext,
) -> tuple[bool, bool]:
    """Read authoritative stop state from the durable latch table."""
    del context
    from backend.risk.safety_latch import get_runtime_stop_state as read_persisted_state

    return await read_persisted_state()


async def get_daily_order_usage(
    context: TradingPipelineContext,
) -> tuple[int, Decimal]:
    now = datetime.now(KST)
    async with get_session() as session:
        result = await session.execute(select(Order))
        records = list(result.scalars())
    daily_records = [
        record
        for record in records
        if record.created_at is not None and _as_kst(record.created_at).date() == now.date()
    ]
    notional = sum(
        (Decimal(record.price) * Decimal(record.quantity) for record in daily_records),
        Decimal("0"),
    )
    return len(daily_records), notional


def _candidate_order_value(candidate_order: Any) -> Decimal | None:
    if hasattr(candidate_order, "model_dump"):
        values = candidate_order.model_dump()
    elif isinstance(candidate_order, dict):
        values = candidate_order
    else:
        values = {
            name: getattr(candidate_order, name, None)
            for name in ("order_value", "notional_value", "quantity", "price")
        }
    raw_value = values.get("order_value") or values.get("notional_value")
    try:
        if raw_value is not None:
            return Decimal(str(raw_value))
        quantity = values.get("quantity")
        price = values.get("price")
        if quantity is None or price is None:
            return None
        return Decimal(str(quantity)) * Decimal(str(price))
    except (InvalidOperation, TypeError, ValueError):
        return None


def _audit_event(
    context: TradingPipelineContext,
    *,
    event_type: str,
    status: str,
    reason: str,
    warnings: list[str],
    blocked_stage: str | None = None,
) -> AuditEvent:
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=blocked_stage,
        reason=reason,
        warnings=warnings,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
