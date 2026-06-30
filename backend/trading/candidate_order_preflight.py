"""P5I CandidateOrderBuilder integration and RiskGuard preflight."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from typing import Any
from zoneinfo import ZoneInfo

from backend.ai.validator import AIDecisionPayload
from backend.deterministic_ids import deterministic_evidence_id
from backend.orders.candidate_builder import CandidateOrderBuilder
from backend.portfolio.models import PortfolioStateSnapshot
from backend.risk.guard import RiskGuard
from backend.risk.risk_result import RiskGuardInput, RiskGuardResult
from backend.strategy.target_weight_models import PortfolioTargetSnapshot
from backend.trading.candidate_order_preflight_models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightLineage,
    CandidateOrderPreflightManifest,
    CandidateOrderPreflightMarketInput,
    CandidateOrderPreflightPolicy,
    CandidateOrderPreflightReasonCode,
    CandidateOrderPreflightSnapshot,
    CandidateOrderPreflightStatus,
    assert_candidate_order_preflight_safe,
    preflight_lineage_from_trade_intent,
)
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trade_intent_contracts import (
    TradeIntentUnusableError,
    assert_trade_intent_matches_inputs,
    assert_trade_intent_ready_for_candidate_order_builder,
)
from backend.trading.trade_intent_models import (
    TradeIntentSideHint,
    TradeIntentSnapshot,
    TradeIntentStatus,
)


KST = ZoneInfo("Asia/Seoul")


class CandidateOrderPreflightError(RuntimeError):
    """Raised when P5I preflight must fail closed before sanitized output."""


class CandidateOrderRiskPreflightBuilder:
    def __init__(
        self,
        *,
        policy: CandidateOrderPreflightPolicy | None = None,
        candidate_builder: CandidateOrderBuilder | None = None,
        risk_guard: RiskGuard | None = None,
    ) -> None:
        self.policy = policy or CandidateOrderPreflightPolicy()
        self.candidate_builder = candidate_builder or CandidateOrderBuilder()
        self.risk_guard = risk_guard or RiskGuard()

    def build(
        self,
        *,
        trade_intent: TradeIntentSnapshot,
        target_snapshot: PortfolioTargetSnapshot,
        bridge_result,
        portfolio_state: PortfolioStateSnapshot,
        market_input: CandidateOrderPreflightMarketInput,
        trading_mode: str = "dry_run",
        run_id: str | None = None,
        now: datetime | None = None,
    ) -> CandidateOrderPreflightSnapshot:
        created_at = (now or datetime.now(KST)).astimezone(KST)
        run_id = run_id or f"p5i-{trade_intent.as_of_date:%Y%m%d}"
        self._assert_inputs_usable(
            trade_intent=trade_intent,
            target_snapshot=target_snapshot,
            bridge_result=bridge_result,
            portfolio_state=portfolio_state,
            market_input=market_input,
        )
        delta = trade_intent.deltas[0]
        snapshot_id = deterministic_evidence_id(
            "COF",
            trade_intent.as_of_date,
            {
                "trade_intent": trade_intent.output_fingerprint,
                "target": target_snapshot.output_fingerprint,
                "bridge": bridge_result.model_dump(mode="json"),
                "portfolio": portfolio_state.output_fingerprint,
                "market": market_input.model_dump(mode="json"),
                "policy": self.policy.model_dump(mode="json"),
                "run_id": run_id,
            },
        )
        base_lineage = preflight_lineage_from_trade_intent(
            trade_intent.lineage,
            preflight_snapshot_id=snapshot_id,
        )

        context = _pipeline_context(
            trade_intent=trade_intent,
            portfolio_state=portfolio_state,
            market_input=market_input,
            trading_mode=trading_mode,
            run_id=run_id,
        )
        decision = _decision_payload(
            delta=delta,
            bridge_result=bridge_result,
        )
        candidate_result = self.candidate_builder.build(context, decision)
        if candidate_result.status == "BLOCKED" or candidate_result.order_intent is None:
            evidence, status, warnings, errors = _blocked_evidence(
                delta=delta,
                lineage=base_lineage,
                reason=str(candidate_result.reason or "Candidate build blocked"),
                violation_codes=candidate_result.violation_codes,
                warnings=candidate_result.warnings,
            )
            return self._snapshot(
                snapshot_id=snapshot_id,
                created_at=created_at,
                status=status,
                trade_intent=trade_intent,
                evidence=evidence,
                lineage=base_lineage,
                warnings=warnings,
                errors=errors,
            )

        builder_notional = Decimal(str(candidate_result.order_intent.notional_value))
        internal_candidate = candidate_result.order_intent.to_candidate_order_dict()
        internal_candidate["sector"] = _sector_for(portfolio_state, delta.symbol)
        internal_candidate["theme"] = _theme_for(portfolio_state, delta.symbol)
        risk_input = RiskGuardInput(
            symbol=delta.symbol,
            trading_mode=str(trading_mode),
            candidate_order=internal_candidate,
            qwen_decision=None,
            portfolio_snapshot=context.portfolio_snapshot,
            account_snapshot=context.account_snapshot,
            market_snapshot=context.market_snapshot,
            run_id=run_id,
            strategy_id=trade_intent.strategy_id,
        )
        risk_result = self.risk_guard.evaluate(risk_input)
        status, reason_codes, next_stage_allowed, warnings, errors = _policy_result(
            risk_result=risk_result,
            trading_mode=trading_mode,
            policy=self.policy,
        )
        evidence = CandidateOrderPreflightEvidence(
            symbol=delta.symbol,
            strategy_id=trade_intent.strategy_id,
            side_hint=delta.side_hint,
            target_weight=delta.target_weight,
            current_weight=delta.current_weight,
            weight_delta=delta.weight_delta,
            builder_status="PASS",
            builder_notional_hint_krw=_money(builder_notional),
            builder_output_redacted=True,
            risk_guard_status=risk_result.status,
            risk_guard_allowed=risk_result.is_allowed,
            risk_guard_score=Decimal(str(risk_result.risk_score)),
            violation_codes=risk_result.violation_codes,
            warnings=[*candidate_result.warnings, *risk_result.warnings],
            reason_codes=reason_codes,
            next_stage_allowed=next_stage_allowed,
            oms_submit_allowed=False,
            lineage=base_lineage,
        )
        return self._snapshot(
            snapshot_id=snapshot_id,
            created_at=created_at,
            status=status,
            trade_intent=trade_intent,
            evidence=evidence,
            lineage=base_lineage,
            warnings=warnings,
            errors=errors,
        )

    def _assert_inputs_usable(
        self,
        *,
        trade_intent: TradeIntentSnapshot,
        target_snapshot: PortfolioTargetSnapshot,
        bridge_result,
        portfolio_state: PortfolioStateSnapshot,
        market_input: CandidateOrderPreflightMarketInput,
    ) -> None:
        if self.policy.allow_network_calls:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if self.policy.allow_oms_submit:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN.value
            )
        if trade_intent.status is not TradeIntentStatus.PASS:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.TRADE_INTENT_NOT_PASS.value
            )
        if trade_intent.manifest.network_calls != 0:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.UPSTREAM_NETWORK_CALLS_NOT_ZERO.value
            )
        if market_input.symbol not in {delta.symbol for delta in trade_intent.deltas}:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.LINEAGE_MISMATCH.value
            )
        try:
            assert_trade_intent_ready_for_candidate_order_builder(trade_intent)
            assert_trade_intent_matches_inputs(
                snapshot=trade_intent,
                target_snapshot=target_snapshot,
                bridge_result=bridge_result,
                portfolio_state=portfolio_state,
            )
        except TradeIntentUnusableError as exc:
            raise CandidateOrderPreflightError(
                CandidateOrderPreflightReasonCode.LINEAGE_MISMATCH.value
            ) from exc

    def _snapshot(
        self,
        *,
        snapshot_id: str,
        created_at: datetime,
        status: CandidateOrderPreflightStatus,
        trade_intent: TradeIntentSnapshot,
        evidence: CandidateOrderPreflightEvidence,
        lineage: CandidateOrderPreflightLineage,
        warnings: list[str],
        errors: list[str],
    ) -> CandidateOrderPreflightSnapshot:
        output_fingerprint = _output_fingerprint(
            as_of_date=trade_intent.as_of_date,
            strategy_id=trade_intent.strategy_id,
            evidence=evidence,
            lineage=lineage,
            policy=self.policy,
        )
        lineage = lineage.model_copy(
            update={"preflight_output_fingerprint": output_fingerprint}
        )
        evidence = evidence.model_copy(update={"lineage": lineage})
        reason_counts = Counter(code.value for code in evidence.reason_codes)
        manifest = CandidateOrderPreflightManifest(
            snapshot_id=snapshot_id,
            strategy_id=trade_intent.strategy_id,
            as_of_date=trade_intent.as_of_date,
            created_at=created_at,
            status=status,
            trade_intent_snapshot_id=trade_intent.snapshot_id,
            trade_intent_output_fingerprint=trade_intent.output_fingerprint,
            risk_guard_status=evidence.risk_guard_status,
            evidence_count=1,
            reason_counts=dict(sorted(reason_counts.items())),
            output_fingerprint=output_fingerprint,
            policy=self.policy.model_dump(mode="json"),
            network_calls=0,
            oms_submit_attempted=False,
        )
        snapshot = CandidateOrderPreflightSnapshot(
            snapshot_id=snapshot_id,
            strategy_id=trade_intent.strategy_id,
            as_of_date=trade_intent.as_of_date,
            created_at=created_at,
            status=status,
            evidence=[evidence],
            lineage=lineage,
            warnings=warnings,
            errors=errors,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        assert_candidate_order_preflight_safe(snapshot.model_dump(mode="json"))
        return snapshot


def _pipeline_context(
    *,
    trade_intent: TradeIntentSnapshot,
    portfolio_state: PortfolioStateSnapshot,
    market_input: CandidateOrderPreflightMarketInput,
    trading_mode: str,
    run_id: str,
) -> TradingPipelineContext:
    delta = trade_intent.deltas[0]
    current_position = portfolio_state.position_by_symbol.get(delta.symbol)
    positions = {}
    if current_position is not None:
        # Internal CandidateOrderBuilder boundary only; never persisted by P5I.
        positions[delta.symbol] = {"quantity": current_position.held_shares}
    pending_orders = [{"symbol": item.symbol} for item in portfolio_state.pending_orders]
    portfolio_snapshot = {
        "total_equity": float(portfolio_state.cash.total_equity_krw),
        "cash": float(portfolio_state.cash.available_cash_krw),
        "current_symbol_weight": float(delta.current_weight),
        "daily_pnl": 0.0,
        "monthly_pnl": 0.0,
        "max_drawdown": 0.0,
        "pending_orders": pending_orders,
        "current_positions": positions,
        "sector_weights": {
            key: float(value)
            for key, value in portfolio_state.exposures.sector_weights.items()
        },
        "theme_weights": {
            key: float(value)
            for key, value in portfolio_state.exposures.theme_weights.items()
        },
    }
    market_snapshot = {
        "avg_trading_value_20d": float(market_input.avg_trading_value_20d_krw),
        "bid_ask_spread_pct": float(market_input.bid_ask_spread_pct),
        "volatility_20d": float(market_input.volatility_20d),
        "market_regime": market_input.market_regime,
        "is_market_open": True,
    }
    return TradingPipelineContext(
        symbol=delta.symbol,
        trade_date=trade_intent.as_of_date,
        trading_mode=str(trading_mode),
        market_data={
            "symbol": delta.symbol,
            "trade_date": trade_intent.as_of_date.isoformat(),
            "close_price": float(market_input.close_price_krw),
        },
        portfolio_snapshot=portfolio_snapshot,
        account_snapshot={
            "total_equity": float(portfolio_state.cash.total_equity_krw),
            "cash": float(portfolio_state.cash.available_cash_krw),
        },
        market_snapshot=market_snapshot,
        source="P5I_FIXTURE",
        run_id=run_id,
        strategy_id=trade_intent.strategy_id,
    )


def _decision_payload(*, delta, bridge_result) -> AIDecisionPayload:
    assert bridge_result.decision is not None
    decision_type = bridge_result.decision.decision
    if delta.side_hint is TradeIntentSideHint.HOLD:
        decision_type = "HOLD"
    return AIDecisionPayload(
        symbol=delta.symbol,
        name=getattr(bridge_result.decision, "name", None),
        decision=decision_type,
        confidence=float(bridge_result.decision.confidence),
        target_weight=float(delta.target_weight),
        max_order_value=int(delta.max_notional_hint),
        valid_until=bridge_result.decision.valid_until.isoformat(),
        reason_codes=bridge_result.decision.reason_codes,
        risk_notes=bridge_result.decision.risk_notes,
        invalidate_if=bridge_result.decision.invalidate_if,
        reason_text=bridge_result.decision.reason_text,
    )


def _blocked_evidence(
    *,
    delta,
    lineage: CandidateOrderPreflightLineage,
    reason: str,
    violation_codes: list[str],
    warnings: list[str],
) -> tuple[
    CandidateOrderPreflightEvidence,
    CandidateOrderPreflightStatus,
    list[str],
    list[str],
]:
    evidence = CandidateOrderPreflightEvidence(
        symbol=delta.symbol,
        strategy_id=delta.strategy_id,
        side_hint=delta.side_hint,
        target_weight=delta.target_weight,
        current_weight=delta.current_weight,
        weight_delta=delta.weight_delta,
        builder_status="BLOCKED",
        builder_notional_hint_krw=Decimal("0"),
        builder_output_redacted=True,
        risk_guard_status=None,
        risk_guard_allowed=False,
        violation_codes=violation_codes,
        warnings=warnings,
        reason_codes=[
            CandidateOrderPreflightReasonCode.CANDIDATE_BUILD_BLOCKED,
            CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
        ],
        next_stage_allowed=False,
        oms_submit_allowed=False,
        lineage=lineage,
    )
    return evidence, CandidateOrderPreflightStatus.FAIL, warnings, [reason]


def _policy_result(
    *,
    risk_result: RiskGuardResult,
    trading_mode: str,
    policy: CandidateOrderPreflightPolicy,
) -> tuple[
    CandidateOrderPreflightStatus,
    list[CandidateOrderPreflightReasonCode],
    bool,
    list[str],
    list[str],
]:
    mode = str(trading_mode).lower()
    if risk_result.status == "FAIL":
        return (
            CandidateOrderPreflightStatus.FAIL,
            [
                CandidateOrderPreflightReasonCode.RISK_GUARD_FAIL,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
            ],
            False,
            risk_result.warnings,
            [risk_result.reason or "Risk Guard failed"],
        )
    if risk_result.status == "WARN":
        if mode in policy.block_warn_modes:
            return (
                CandidateOrderPreflightStatus.FAIL,
                [
                    CandidateOrderPreflightReasonCode.RISK_GUARD_WARN_LIVE_AUTO_BLOCKED,
                    CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
                ],
                False,
                risk_result.warnings,
                ["Risk Guard WARN is blocked in live_auto"],
            )
        return (
            CandidateOrderPreflightStatus.WARN,
            [
                CandidateOrderPreflightReasonCode.RISK_GUARD_WARN_REVIEW_REQUIRED,
                CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
            ],
            True,
            risk_result.warnings,
            [],
        )
    return (
        CandidateOrderPreflightStatus.PASS,
        [
            CandidateOrderPreflightReasonCode.PREFLIGHT_PASS,
            CandidateOrderPreflightReasonCode.OMS_SUBMIT_FORBIDDEN,
        ],
        True,
        [],
        [],
    )


def _sector_for(portfolio_state: PortfolioStateSnapshot, symbol: str) -> str | None:
    position = portfolio_state.position_by_symbol.get(symbol)
    return position.sector if position is not None else None


def _theme_for(portfolio_state: PortfolioStateSnapshot, symbol: str) -> str | None:
    position = portfolio_state.position_by_symbol.get(symbol)
    return position.theme if position is not None else None


def _money(value: Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_DOWN)


def _output_fingerprint(
    *,
    as_of_date,
    strategy_id: str,
    evidence: CandidateOrderPreflightEvidence,
    lineage: CandidateOrderPreflightLineage,
    policy: CandidateOrderPreflightPolicy,
) -> str:
    payload = {
        "schema_version": CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
        "strategy_id": strategy_id,
        "as_of_date": as_of_date.isoformat(),
        "evidence": _hash_evidence(evidence),
        "lineage": lineage.model_dump(
            mode="json",
            exclude={"preflight_output_fingerprint"},
        ),
        "policy": policy.model_dump(mode="json"),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _hash_evidence(evidence: CandidateOrderPreflightEvidence) -> dict[str, Any]:
    payload = evidence.model_dump(mode="json")
    payload["lineage"].pop("preflight_output_fingerprint", None)
    return payload
