"""P7I deterministic multi-run aggregation and readiness gate."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    assert_multirun_input_safe,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    MultirunReadinessMetrics,
    MultirunReadinessPolicy,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
    expected_multirun_status,
    kis_virtual_multirun_readiness_fingerprint,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)


class VirtualMultirunReadinessBuildError(RuntimeError):
    """Raised when P7I inputs cannot be aggregated safely."""


def build_multirun_readiness(
    inputs: list[PaperRunReadinessInput],
    *,
    policy: MultirunReadinessPolicy | None = None,
    now: datetime,
) -> KisVirtualMultirunReadinessEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualMultirunReadinessBuildError("P7I_TIME_NOT_AWARE")
    if not inputs:
        raise VirtualMultirunReadinessBuildError("P7I_INPUTS_REQUIRED")
    effective_policy = policy or MultirunReadinessPolicy()
    ordered = sorted(inputs, key=lambda item: item.promotion.promotion_id)
    promotion_ids = [item.promotion.promotion_id for item in ordered]
    paper_run_ids = [item.promotion.paper_run_id for item in ordered]
    fingerprints = [item.input_fingerprint for item in ordered]
    if len(set(promotion_ids)) != len(ordered):
        raise VirtualMultirunReadinessBuildError("P7I_DUPLICATE_PROMOTION")
    if len(set(paper_run_ids)) != len(ordered):
        raise VirtualMultirunReadinessBuildError("P7I_DUPLICATE_PAPER_RUN")
    if len(set(fingerprints)) != len(ordered):
        raise VirtualMultirunReadinessBuildError("P7I_DUPLICATE_INPUT_FINGERPRINT")
    try:
        for item in ordered:
            assert_multirun_input_safe(item)
    except Exception as exc:
        raise VirtualMultirunReadinessBuildError("P7I_INPUT_UNSAFE") from exc

    metrics = _aggregate(ordered)
    status = expected_multirun_status(effective_policy, metrics)
    reasons = _reason_codes(effective_policy, metrics, status)
    payload = {
        "status": status.value,
        "policy": effective_policy.model_dump(mode="json"),
        "metrics": metrics.model_dump(mode="json"),
        "promotion_ids": promotion_ids,
        "paper_run_ids": sorted(paper_run_ids),
        "paper_session_ids": sorted(
            {item.promotion.paper_session_id for item in ordered}
        ),
        "input_fingerprints": sorted(fingerprints),
        "reason_codes": sorted(reasons),
        "virtual_execution_allowed": False,
        "next_step": "OPERATOR_VIRTUAL_EXECUTION_REVIEW",
        "network_calls": 0,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = kis_virtual_multirun_readiness_fingerprint(payload)
    return KisVirtualMultirunReadinessEvidence(
        readiness_id="MVR-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        policy=effective_policy,
        metrics=metrics,
        **{key: value for key, value in payload.items() if key not in {"policy", "metrics"}},
    )


def _aggregate(inputs: list[PaperRunReadinessInput]) -> MultirunReadinessMetrics:
    count = len(inputs)
    ready_count = sum(
        item.promotion.status is PaperRunPromotionStatus.READY for item in inputs
    )
    parity_count = sum(
        item.promotion.ledger_fingerprint == item.promotion.replay_fingerprint
        for item in inputs
    )
    failure_runs = sum(item.promotion.failed_count > 0 for item in inputs)
    rollback_runs = sum(item.rollback_count > 0 for item in inputs)
    session_dates = [item.session_date for item in inputs]
    pnl_values = [item.pnl_proxy_krw for item in inputs]
    total_cash = sum(
        (item.promotion.total_cash_impact_krw for item in inputs), Decimal("0")
    )
    return MultirunReadinessMetrics(
        run_count=count,
        ready_promotion_count=ready_count,
        ineligible_promotion_count=count - ready_count,
        session_count=len({item.promotion.paper_session_id for item in inputs}),
        strategy_count=len({item.strategy_id for item in inputs}),
        batch_count=len({item.batch_id for item in inputs}),
        period_days=(max(session_dates) - min(session_dates)).days + 1,
        total_executed_items=sum(item.promotion.executed_count for item in inputs),
        total_failed_items=sum(item.promotion.failed_count for item in inputs),
        total_skipped_items=sum(item.promotion.skipped_count for item in inputs),
        total_cash_impact_krw=total_cash,
        gross_notional_krw=sum(
            (item.gross_notional_krw for item in inputs), Decimal("0")
        ),
        estimated_cost_krw=sum(
            (item.estimated_cost_krw for item in inputs), Decimal("0")
        ),
        estimated_tax_krw=sum(
            (item.estimated_tax_krw for item in inputs), Decimal("0")
        ),
        estimated_slippage_krw=sum(
            (item.estimated_slippage_krw for item in inputs), Decimal("0")
        ),
        symbol_count=len({symbol for item in inputs for symbol in item.symbols}),
        positive_cash_impact_count=sum(
            item.promotion.total_cash_impact_krw > 0 for item in inputs
        ),
        negative_cash_impact_count=sum(
            item.promotion.total_cash_impact_krw < 0 for item in inputs
        ),
        max_single_run_loss_krw=max(
            (max(-value, Decimal("0")) for value in pnl_values),
            default=Decimal("0"),
        ),
        cumulative_pnl_proxy_krw=sum(pnl_values, Decimal("0")),
        replay_parity_rate=Decimal(parity_count) / Decimal(count),
        failure_rate=Decimal(failure_runs) / Decimal(count),
        rollback_rate=Decimal(rollback_runs) / Decimal(count),
    )


def _reason_codes(
    policy: MultirunReadinessPolicy,
    metrics: MultirunReadinessMetrics,
    status: MultirunReadinessStatus,
) -> list[str]:
    reasons: list[str] = ["P7I_REVIEW_ONLY_NO_SUBMIT"]
    if metrics.ineligible_promotion_count:
        reasons.append("P7I_INELIGIBLE_PROMOTION_INCLUDED")
    if metrics.run_count < policy.min_ready_runs:
        reasons.append("P7I_MIN_READY_RUNS_NOT_MET")
    if not (
        metrics.session_count >= policy.min_session_count
        or metrics.period_days >= policy.min_period_days
    ):
        reasons.append("P7I_SESSION_OR_PERIOD_DIVERSITY_NOT_MET")
    if not (
        metrics.strategy_count >= policy.min_strategy_or_batch_count
        or metrics.batch_count >= policy.min_strategy_or_batch_count
    ):
        reasons.append("P7I_STRATEGY_OR_BATCH_DIVERSITY_NOT_MET")
    if metrics.replay_parity_rate != Decimal("1"):
        reasons.append("P7I_REPLAY_PARITY_NOT_MET")
    if metrics.failure_rate or metrics.total_failed_items:
        reasons.append("P7I_FAILURE_RATE_NOT_ZERO")
    if metrics.rollback_rate:
        reasons.append("P7I_ROLLBACK_RATE_NOT_ZERO")
    if metrics.total_skipped_items:
        reasons.append("P7I_SKIPPED_ITEMS_NOT_ZERO")
    if metrics.max_single_run_loss_krw > policy.max_single_run_loss_krw:
        reasons.append("P7I_MAX_SINGLE_RUN_LOSS_EXCEEDED")
    if metrics.cumulative_pnl_proxy_krw < policy.min_cumulative_pnl_proxy_krw:
        reasons.append("P7I_CUMULATIVE_PNL_PROXY_TOO_NEGATIVE")
    if status is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY:
        reasons.append("P7I_MULTIRUN_CRITERIA_PASS")
    return reasons
