"""P6G fail-closed contracts and operator-safe evidence export."""

from __future__ import annotations

from typing import Any

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.replay_batch_models import PromotionStatus
from backend.paper_trading.promotion_evidence_models import (
    KIS_VIRTUAL_NEXT_STEP,
    PromotionEvidencePack,
    ReadinessStatus,
    VirtualReadinessDecision,
)


class PromotionEvidenceContractError(RuntimeError):
    """Raised when P6G evidence is incomplete, unsafe, or mismatched."""


def assert_promotion_evidence_safe(pack: PromotionEvidencePack) -> None:
    try:
        validated = PromotionEvidencePack.model_validate(pack.model_dump(mode="python"))
        assert_paper_ledger_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_INVALID") from exc
    if pack.promotion_status is not PromotionStatus.PASS:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_NOT_PASS")
    if pack.network_calls != 0:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_NETWORK_CALLS_NONZERO")
    if pack.oms_submit_attempted:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_OMS_SUBMIT_ATTEMPTED")
    if pack.contains_broker_identifiers:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_BROKER_IDENTIFIER_PRESENT")
    if pack.live_auto_enabled or pack.kis_real_order_enabled:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_LIVE_FLAG_ENABLED")
    if any(not item.passed for item in pack.criteria):
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_CRITERION_FAILED")
    if pack.metrics_summary.failure_day_count or pack.metrics_summary.skipped_day_count:
        raise PromotionEvidenceContractError("PROMOTION_EVIDENCE_UNPROMOTABLE_DAY")


def assert_virtual_readiness_safe(decision: VirtualReadinessDecision) -> None:
    try:
        validated = VirtualReadinessDecision.model_validate(
            decision.model_dump(mode="python")
        )
        assert_paper_ledger_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_INVALID") from exc
    if decision.next_step != KIS_VIRTUAL_NEXT_STEP:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_NEXT_STEP_UNSAFE")
    if decision.network_calls != 0:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_NETWORK_CALLS_NONZERO")
    if decision.oms_submit_attempted or decision.kis_virtual_call_attempted:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_CALL_ATTEMPTED")
    if decision.contains_broker_identifiers:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_BROKER_IDENTIFIER_PRESENT")
    if decision.live_auto_enabled or decision.kis_real_order_enabled:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_LIVE_FLAG_ENABLED")
    if decision.kis_virtual_allowed and decision.status is not ReadinessStatus.READY:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_ALLOW_STATUS_MISMATCH")


def assert_evidence_bundle_safe(
    pack: PromotionEvidencePack,
    decision: VirtualReadinessDecision,
) -> None:
    assert_promotion_evidence_safe(pack)
    assert_virtual_readiness_safe(decision)
    if decision.pack_id != pack.pack_id:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_PACK_ID_MISMATCH")
    if decision.pack_fingerprint != pack.output_fingerprint:
        raise PromotionEvidenceContractError("VIRTUAL_READINESS_PACK_FINGERPRINT_MISMATCH")


def export_evidence_json(
    pack: PromotionEvidencePack,
    decision: VirtualReadinessDecision,
) -> dict[str, Any]:
    """Return a combined, ledger-safe evidence document for operator review."""
    assert_evidence_bundle_safe(pack, decision)
    bundle = {
        "schema_version": pack.schema_version,
        "promotion_evidence_pack": pack.model_dump(mode="json"),
        "virtual_readiness_decision": decision.model_dump(mode="json"),
    }
    assert_paper_ledger_safe(bundle)
    return bundle


def render_evidence_markdown(
    pack: PromotionEvidencePack,
    decision: VirtualReadinessDecision,
) -> str:
    """Render an operator-review Markdown summary (no secrets or raw payloads)."""
    assert_evidence_bundle_safe(pack, decision)
    metrics = pack.metrics_summary
    lines: list[str] = []
    lines.append("# Paper Promotion Evidence Pack")
    lines.append("")
    lines.append(f"- Pack ID: `{pack.pack_id}`")
    lines.append(f"- Strategy: `{pack.strategy_id}`")
    lines.append(f"- Replay batch: `{pack.batch_id}`")
    lines.append(f"- Promotion decision: `{pack.promotion_decision_id}` ({pack.promotion_status.value})")
    lines.append(f"- Date range: {pack.start_date.isoformat()} → {pack.end_date.isoformat()}")
    lines.append(f"- Created at: {pack.created_at.isoformat()}")
    lines.append("")
    lines.append("## Aggregate metrics")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Scheduled days | {metrics.scheduled_day_count} |")
    lines.append(f"| Trade sessions | {metrics.trade_session_count} |")
    lines.append(f"| No-trade days | {metrics.no_trade_day_count} |")
    lines.append(f"| Compounded return | {metrics.compounded_return_rate} |")
    lines.append(f"| Max drawdown | {metrics.max_drawdown_rate} |")
    lines.append(f"| Aggregate turnover | {metrics.aggregate_turnover_rate} |")
    lines.append(f"| Cost rate | {metrics.cost_rate} |")
    lines.append(f"| Slippage rate | {metrics.slippage_rate} |")
    lines.append(f"| Risk-guard blocks | {metrics.risk_guard_block_count} |")
    lines.append(f"| No-trade ratio | {metrics.no_trade_ratio} |")
    lines.append("")
    lines.append("## Evidence criteria")
    lines.append("")
    for item in pack.criteria:
        mark = "x" if item.passed else " "
        detail = f" — {item.detail}" if item.detail else ""
        lines.append(f"- [{mark}] {item.code}{detail}")
    lines.append("")
    lines.append("## Warnings")
    lines.append("")
    if pack.warnings:
        for warning in pack.warnings:
            state = "resolved" if warning.resolved else "UNRESOLVED"
            detail = f" — {warning.detail}" if warning.detail else ""
            lines.append(f"- [{warning.severity.value}] {warning.code} ({state}){detail}")
    else:
        lines.append("- None")
    lines.append("")
    lines.append("## KIS virtual readiness")
    lines.append("")
    lines.append(f"- Decision ID: `{decision.decision_id}`")
    lines.append(f"- Status: **{decision.status.value}**")
    lines.append(f"- KIS virtual allowed: {str(decision.kis_virtual_allowed).lower()}")
    lines.append(f"- Next step: {decision.next_step}")
    lines.append(f"- Evaluated at: {decision.evaluated_at.isoformat()}")
    lines.append(f"- Reason codes: {', '.join(decision.reason_codes)}")
    lines.append(f"- LIVE_AUTO_ENABLED: {str(decision.live_auto_enabled).lower()}")
    lines.append(f"- KIS_REAL_ORDER_ENABLED: {str(decision.kis_real_order_enabled).lower()}")
    lines.append("")
    return "\n".join(lines)
