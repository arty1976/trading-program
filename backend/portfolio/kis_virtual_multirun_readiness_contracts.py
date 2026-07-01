"""P7I fail-closed contracts and operator-safe exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_paper_promotion_contracts import (
    assert_paper_run_promotion_evidence_safe,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
    kis_virtual_multirun_readiness_fingerprint,
    paper_run_readiness_input_fingerprint,
)


class VirtualMultirunReadinessContractError(RuntimeError):
    """Raised when P7I input or output evidence is unsafe."""


def assert_multirun_input_safe(value: PaperRunReadinessInput) -> None:
    try:
        validated = PaperRunReadinessInput.model_validate(
            value.model_dump(mode="python")
        )
        assert_paper_run_promotion_evidence_safe(validated.promotion)
        assert_virtual_order_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualMultirunReadinessContractError("P7I_INPUT_UNSAFE") from exc
    if paper_run_readiness_input_fingerprint(value) != value.input_fingerprint:
        raise VirtualMultirunReadinessContractError("P7I_INPUT_FINGERPRINT_MISMATCH")
    if value.promotion.ledger_fingerprint != value.promotion.replay_fingerprint:
        raise VirtualMultirunReadinessContractError("P7I_LEDGER_REPLAY_MISMATCH")
    if any(
        (
            value.promotion.submitted,
            value.promotion.order_endpoint_called,
            value.promotion.signing_endpoint_called,
            value.promotion.cash_order_endpoint_called,
            value.promotion.oms_submit_attempted,
            value.promotion.live_auto_enabled,
            value.promotion.kis_real_order_enabled,
        )
    ):
        raise VirtualMultirunReadinessContractError("P7I_EXECUTION_FLAG_FORBIDDEN")


def assert_multirun_readiness_safe(
    evidence: KisVirtualMultirunReadinessEvidence,
) -> None:
    try:
        validated = KisVirtualMultirunReadinessEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_virtual_order_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualMultirunReadinessContractError("P7I_READINESS_UNSAFE") from exc
    if (
        kis_virtual_multirun_readiness_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise VirtualMultirunReadinessContractError("P7I_READINESS_FINGERPRINT_MISMATCH")
    if evidence.virtual_execution_allowed:
        raise VirtualMultirunReadinessContractError("P7I_EXECUTION_PERMISSION_FORBIDDEN")
    if any(
        (
            evidence.network_calls,
            evidence.submitted,
            evidence.order_endpoint_called,
            evidence.signing_endpoint_called,
            evidence.cash_order_endpoint_called,
            evidence.oms_submit_attempted,
            evidence.live_auto_enabled,
            evidence.kis_real_order_enabled,
        )
    ):
        raise VirtualMultirunReadinessContractError("P7I_EXECUTION_FLAG_FORBIDDEN")


def assert_virtual_execution_review_ready(
    evidence: KisVirtualMultirunReadinessEvidence,
) -> None:
    assert_multirun_readiness_safe(evidence)
    if evidence.status is not MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY:
        raise VirtualMultirunReadinessContractError("P7I_NOT_REVIEW_READY")


def export_multirun_readiness_json(
    evidence: KisVirtualMultirunReadinessEvidence,
) -> dict[str, Any]:
    assert_multirun_readiness_safe(evidence)
    bundle = {
        "schema_version": evidence.schema_version,
        "kis_virtual_multirun_readiness": evidence.model_dump(mode="json"),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_multirun_readiness_markdown(
    evidence: KisVirtualMultirunReadinessEvidence,
) -> str:
    export_multirun_readiness_json(evidence)
    metrics = evidence.metrics
    lines = [
        "# KIS Virtual Multi-Run Readiness Evidence",
        "",
        f"- Readiness ID: `{evidence.readiness_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Runs / sessions / strategies / batches: {metrics.run_count} / "
        f"{metrics.session_count} / {metrics.strategy_count} / {metrics.batch_count}",
        f"- Period days: {metrics.period_days}",
        f"- Executed / failed / skipped items: {metrics.total_executed_items} / "
        f"{metrics.total_failed_items} / {metrics.total_skipped_items}",
        f"- Gross notional (KRW): {metrics.gross_notional_krw}",
        f"- Cost / tax / slippage (KRW): {metrics.estimated_cost_krw} / "
        f"{metrics.estimated_tax_krw} / {metrics.estimated_slippage_krw}",
        f"- Cumulative PnL proxy (KRW): {metrics.cumulative_pnl_proxy_krw}",
        f"- Replay / failure / rollback rates: {metrics.replay_parity_rate} / "
        f"{metrics.failure_rate} / {metrics.rollback_rate}",
        "- Virtual execution allowed: false",
        "- Submitted: false",
        "- Order/signing/cash-order endpoints called: false",
        "- OMS submit attempted: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Reason codes",
        "",
    ]
    lines.extend(f"- `{reason}`" for reason in evidence.reason_codes)
    lines.append("")
    return "\n".join(lines)
