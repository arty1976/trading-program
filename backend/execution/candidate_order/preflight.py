"""P5I Candidate Order Preflight with Risk Guard validation.

No network calls. oms_submit_attempted remains false.
Approval Gate is NOT called.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.execution.candidate_order.builder import (
    BuilderResult,
    CandidateOrderBuilder,
    InternalCandidateOrder,
    MarketDataInput,
    PortfolioDataInput,
    TradeIntentDeltaInput,
)
from backend.execution.candidate_order.models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightManifest,
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightSnapshot,
    CandidateOrderPreflightStatus,
    _assert_preflight_safe,
)
from backend.logging_utils import get_logger
from backend.risk.guard import RiskGuard
from backend.risk.risk_result import RiskGuardInput, RiskGuardResult

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


class CandidateOrderPreflight:
    """Runs candidate order building and risk guard preflight.

    CRITICAL:
    - No network calls
    - oms_submit_attempted = False (always)
    - Approval Gate is NOT called
    - No live_auto or live_approval activation
    - Computed quantity/price are REDACTED in all external outputs
    """

    def __init__(
        self,
        *,
        builder: CandidateOrderBuilder | None = None,
        risk_guard: RiskGuard | None = None,
    ) -> None:
        self.builder = builder or CandidateOrderBuilder()
        self.risk_guard = risk_guard or RiskGuard()

    def run(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
        *,
        as_of_date: date | None = None,
        now: datetime | None = None,
    ) -> CandidateOrderPreflightSnapshot:
        """Run the full preflight: build candidate order + risk guard validation."""
        created_at = (now or datetime.now(KST)).astimezone(KST)
        as_of_date = as_of_date or date.today()
        snapshot_id = f"COF-{as_of_date:%Y%m%d}-{uuid4().hex}"

        builder_result = self.builder.build(delta, market, portfolio)

        risk_result: RiskGuardResult | None = None
        if builder_result.status == "PASS" and builder_result.order is not None:
            risk_result = self._run_risk_guard(
                delta=delta,
                market=market,
                portfolio=portfolio,
                order=builder_result.order,
            )

        evidence, status, warnings, errors = self._build_evidence(
            delta=delta,
            builder_result=builder_result,
            risk_result=risk_result,
        )

        return self._build_snapshot(
            snapshot_id=snapshot_id,
            created_at=created_at,
            as_of_date=as_of_date,
            status=status,
            evidence=evidence,
            warnings=warnings,
            errors=errors,
            strategy_id=delta.strategy_id,
        )

    def _run_risk_guard(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
        order: InternalCandidateOrder,
    ) -> RiskGuardResult:
        """Run risk guard validation using evidence only (no network calls)."""
        internal_candidate = {
            "symbol": order.symbol,
            "side": order.side,
            "decision": order.decision,
            "quantity": order.quantity,
            "price": order.price,
            "order_value": order.notional_value,
            "notional_value": order.notional_value,
            "target_weight": float(order.target_weight),
            "max_order_value": order.max_order_value,
            "sector": portfolio.sector,
            "theme": portfolio.theme,
        }

        portfolio_snapshot = {
            "total_equity": float(portfolio.total_equity_krw),
            "cash": float(portfolio.available_cash_krw),
            "current_symbol_weight": float(delta.current_weight),
            "daily_pnl": 0.0,
            "monthly_pnl": 0.0,
            "max_drawdown": 0.0,
            "pending_orders": [],
            "current_positions": {},
            "sector_weights": {
                key: float(value) for key, value in portfolio.sector_weights.items()
            },
            "theme_weights": {
                key: float(value) for key, value in portfolio.theme_weights.items()
            },
        }

        market_snapshot = {
            "avg_trading_value_20d": float(market.avg_trading_value_20d_krw),
            "bid_ask_spread_pct": 0.001,
            "volatility_20d": 0.01,
            "market_regime": "risk_on",
            "is_market_open": True,
        }

        risk_input = RiskGuardInput(
            symbol=delta.symbol,
            trading_mode="dry_run",
            candidate_order=internal_candidate,
            qwen_decision=None,
            portfolio_snapshot=portfolio_snapshot,
            account_snapshot={
                "total_equity": float(portfolio.total_equity_krw),
                "cash": float(portfolio.available_cash_krw),
            },
            market_snapshot=market_snapshot,
            run_id=delta.run_id,
            strategy_id=delta.strategy_id,
        )

        return self.risk_guard.evaluate(risk_input)

    def _build_evidence(
        self,
        delta: TradeIntentDeltaInput,
        builder_result: BuilderResult,
        risk_result: RiskGuardResult | None,
    ) -> tuple[
        CandidateOrderPreflightEvidence,
        CandidateOrderPreflightStatus,
        list[str],
        list[str],
    ]:
        """Build redacted evidence from builder and risk guard results."""

        if builder_result.status == "BLOCKED":
            reason_codes = [
                CandidateOrderPreflightReasonCode.BUILDER_BLOCKED,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED,
            ]
            if "HOLD_NO_ORDER" in builder_result.violation_codes:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.BUILDER_HOLD_NO_ORDER)
            elif "INSUFFICIENT_CASH" in builder_result.violation_codes:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.BUILDER_INSUFFICIENT_CASH)
            elif "BUY_QUANTITY_ZERO" in builder_result.violation_codes:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.BUILDER_QUANTITY_ZERO)
            elif any("NO_POSITION" in code for code in builder_result.violation_codes):
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.BUILDER_NO_POSITION)

            evidence = CandidateOrderPreflightEvidence(
                symbol=delta.symbol,
                strategy_id=delta.strategy_id,
                side_hint=delta.side_hint,
                current_weight=delta.current_weight,
                target_weight=delta.target_weight,
                weight_delta=delta.weight_delta,
                builder_passed=False,
                builder_quantity_valid=False,
                builder_price_valid=False,
                builder_notional_within_limit=False,
                builder_notional_hint_krw=Decimal("0"),
                builder_output_redacted=True,
                risk_guard_passed=False,
                risk_guard_allowed=False,
                risk_position_size_ok=False,
                risk_sector_concentration_ok=False,
                risk_leverage_ok=False,
                risk_liquidity_ok=False,
                risk_cash_ratio_ok=False,
                violation_codes=builder_result.violation_codes,
                warnings=builder_result.warnings,
                reason_codes=reason_codes,
                next_stage_allowed=False,
                oms_submit_allowed=False,
                approval_gate_called=False,
                network_calls=0,
            )
            return (
                evidence,
                CandidateOrderPreflightStatus.FAIL,
                builder_result.warnings,
                [builder_result.reason or "Builder blocked"],
            )

        assert builder_result.order is not None

        if risk_result is None:
            evidence = CandidateOrderPreflightEvidence(
                symbol=delta.symbol,
                strategy_id=delta.strategy_id,
                side_hint=delta.side_hint,
                current_weight=delta.current_weight,
                target_weight=delta.target_weight,
                weight_delta=delta.weight_delta,
                builder_passed=True,
                builder_quantity_valid=builder_result.quantity_valid,
                builder_price_valid=builder_result.price_valid,
                builder_notional_within_limit=builder_result.notional_within_limit,
                builder_notional_hint_krw=builder_result.notional_hint_krw,
                builder_output_redacted=True,
                risk_guard_passed=False,
                risk_guard_allowed=False,
                reason_codes=[
                    CandidateOrderPreflightReasonCode.RISK_GUARD_FAIL,
                    CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                    CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED,
                ],
                violation_codes=["RISK_GUARD_NOT_RUN"],
                next_stage_allowed=False,
                oms_submit_allowed=False,
                approval_gate_called=False,
                network_calls=0,
            )
            return evidence, CandidateOrderPreflightStatus.FAIL, [], ["Risk guard was not run"]

        violation_codes = risk_result.violation_codes
        risk_position_size_ok = "POSITION_WEIGHT_EXCEEDED" not in violation_codes
        risk_sector_concentration_ok = "SECTOR_WEIGHT_EXCEEDED" not in violation_codes
        risk_leverage_ok = True
        risk_liquidity_ok = "ORDER_VALUE_LIQUIDITY_EXCEEDED" not in violation_codes
        risk_cash_ratio_ok = "CASH_RATIO_TOO_LOW" not in violation_codes

        if risk_result.status == "FAIL" or not risk_result.is_allowed:
            status = CandidateOrderPreflightStatus.FAIL
            reason_codes = [
                CandidateOrderPreflightReasonCode.RISK_GUARD_FAIL,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED,
            ]
            if not risk_position_size_ok:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.RISK_POSITION_SIZE_EXCEEDED)
            if not risk_sector_concentration_ok:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.RISK_SECTOR_CONCENTRATION_EXCEEDED)
            if not risk_liquidity_ok:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.RISK_LIQUIDITY_EXCEEDED)
            if not risk_cash_ratio_ok:
                reason_codes.insert(0, CandidateOrderPreflightReasonCode.RISK_CASH_RATIO_TOO_LOW)
            next_stage_allowed = False
            errors = [risk_result.reason or "Risk Guard failed"]
        elif risk_result.status == "WARN":
            status = CandidateOrderPreflightStatus.WARN
            reason_codes = [
                CandidateOrderPreflightReasonCode.RISK_GUARD_WARN,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED,
            ]
            next_stage_allowed = True
            errors = []
        else:
            status = CandidateOrderPreflightStatus.PASS
            reason_codes = [
                CandidateOrderPreflightReasonCode.BUILDER_PASS,
                CandidateOrderPreflightReasonCode.RISK_GUARD_PASS,
                CandidateOrderPreflightReasonCode.PREFLIGHT_PASS,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                CandidateOrderPreflightReasonCode.APPROVAL_GATE_NOT_CALLED,
            ]
            next_stage_allowed = True
            errors = []

        evidence = CandidateOrderPreflightEvidence(
            symbol=delta.symbol,
            strategy_id=delta.strategy_id,
            side_hint=delta.side_hint,
            current_weight=delta.current_weight,
            target_weight=delta.target_weight,
            weight_delta=delta.weight_delta,
            builder_passed=True,
            builder_quantity_valid=builder_result.quantity_valid,
            builder_price_valid=builder_result.price_valid,
            builder_notional_within_limit=builder_result.notional_within_limit,
            builder_notional_hint_krw=builder_result.notional_hint_krw,
            builder_output_redacted=True,
            risk_guard_passed=risk_result.status == "PASS" and risk_result.is_allowed,
            risk_guard_allowed=risk_result.is_allowed,
            risk_position_size_ok=risk_position_size_ok,
            risk_sector_concentration_ok=risk_sector_concentration_ok,
            risk_leverage_ok=risk_leverage_ok,
            risk_liquidity_ok=risk_liquidity_ok,
            risk_cash_ratio_ok=risk_cash_ratio_ok,
            risk_guard_status=risk_result.status,
            risk_guard_score=Decimal(str(risk_result.risk_score)),
            violation_codes=violation_codes,
            warnings=[*builder_result.warnings, *risk_result.warnings],
            reason_codes=reason_codes,
            next_stage_allowed=next_stage_allowed,
            oms_submit_allowed=False,
            approval_gate_called=False,
            network_calls=0,
        )
        return (
            evidence,
            status,
            [*builder_result.warnings, *risk_result.warnings],
            errors,
        )

    def _build_snapshot(
        self,
        *,
        snapshot_id: str,
        created_at: datetime,
        as_of_date: date,
        status: CandidateOrderPreflightStatus,
        evidence: CandidateOrderPreflightEvidence,
        warnings: list[str],
        errors: list[str],
        strategy_id: str,
    ) -> CandidateOrderPreflightSnapshot:
        """Build the final preflight snapshot with redacted evidence."""
        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            strategy_id=strategy_id,
            evidence=evidence,
        )

        reason_counts = Counter(code.value for code in evidence.reason_codes)
        manifest = CandidateOrderPreflightManifest(
            snapshot_id=snapshot_id,
            strategy_id=strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=status,
            evidence_count=1,
            reason_counts=dict(sorted(reason_counts.items())),
            output_fingerprint=output_fingerprint,
            policy={
                "max_single_order_value_krw": str(self.builder.max_single_order_value_krw),
                "max_liquidity_participation_rate": str(self.builder.max_liquidity_participation_rate),
                "max_position_weight": str(self.builder.max_position_weight),
                "oms_submit_allowed": False,
                "approval_gate_called": False,
                "network_calls_allowed": False,
            },
            network_calls=0,
            oms_submit_attempted=False,
            approval_gate_called=False,
        )

        snapshot = CandidateOrderPreflightSnapshot(
            snapshot_id=snapshot_id,
            schema_version=CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
            strategy_id=strategy_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=status,
            evidence=[evidence],
            warnings=warnings,
            errors=errors,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        _assert_preflight_safe(snapshot.model_dump(mode="json"))
        return snapshot


def _output_fingerprint(
    *,
    as_of_date: date,
    strategy_id: str,
    evidence: CandidateOrderPreflightEvidence,
) -> str:
    """Compute SHA-256 fingerprint of the redacted evidence."""
    import hashlib
    payload = {
        "schema_version": CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
        "strategy_id": strategy_id,
        "as_of_date": as_of_date.isoformat(),
        "evidence": evidence.model_dump(mode="json"),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
