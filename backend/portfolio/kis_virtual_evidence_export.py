"""P6I operator-safe JSON/Markdown export of KIS virtual evidence."""

from __future__ import annotations

from typing import Any

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_evidence_contracts import (
    evaluate_kis_virtual_readiness,
)
from backend.portfolio.kis_virtual_evidence_models import StoredKisVirtualEvidence


class KisVirtualEvidenceExportError(RuntimeError):
    """Raised when evidence cannot be exported safely."""


def export_evidence_json(stored: StoredKisVirtualEvidence) -> dict[str, Any]:
    """Return a secret-safe / order-field-safe evidence document."""
    outcome = evaluate_kis_virtual_readiness(stored)
    bundle = {
        "schema_version": "p6i.v1",
        "readiness_outcome": outcome.value,
        "kis_virtual_evidence": stored.model_dump(mode="json"),
    }
    try:
        assert_portfolio_state_safe(bundle)
    except ValueError as exc:
        raise KisVirtualEvidenceExportError("KIS_VIRTUAL_EVIDENCE_EXPORT_UNSAFE") from exc
    return bundle


def render_evidence_markdown(stored: StoredKisVirtualEvidence) -> str:
    outcome = evaluate_kis_virtual_readiness(stored)
    # Fail-closed: the rendered text must itself be free of secrets/order fields.
    assert_portfolio_state_safe(stored.model_dump(mode="json"))
    lines: list[str] = []
    lines.append("# KIS Virtual Read-Only Evidence")
    lines.append("")
    lines.append(f"- Smoke result: `{stored.smoke_result_id}`")
    lines.append(f"- Readiness pack: `{stored.readiness_pack_id}`")
    decision_id = stored.readiness_decision_id or "n/a"
    lines.append(f"- Readiness decision: `{decision_id}`")
    lines.append(f"- Smoke status: {stored.status} ({stored.mode})")
    lines.append(f"- Source: {stored.source}")
    lines.append(f"- Readiness outcome: **{outcome.value}**")
    lines.append(f"- Recorded at: {stored.created_at.isoformat()}")
    lines.append("")
    lines.append("## Safe counts")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("| --- | --- |")
    lines.append(f"| Cash records | {stored.cash_count} |")
    lines.append(f"| Position count | {stored.position_count} |")
    lines.append(f"| Pending order count | {stored.pending_order_count} |")
    lines.append(f"| Network calls | {stored.network_calls} |")
    lines.append("")
    if stored.portfolio_evidence is not None:
        evidence = stored.portfolio_evidence
        lines.append("## Portfolio state evidence")
        lines.append("")
        lines.append(f"- Evidence ID: `{evidence.evidence_id}`")
        lines.append(f"- Snapshot: `{evidence.portfolio_snapshot_id}`")
        lines.append(f"- Status: {evidence.status.value}")
        lines.append(f"- As-of date: {evidence.as_of_date.isoformat()}")
        lines.append(f"- Cash weight: {evidence.cash_weight}")
        lines.append(f"- Reason codes: {', '.join(evidence.state_reason_codes) or 'n/a'}")
        lines.append("")
    lines.append("## Operator reviews")
    lines.append("")
    if stored.reviews:
        for review in stored.reviews:
            lines.append(
                f"- [{review.decision.value}] {review.operator_name}"
                f" @ {review.reviewed_at.isoformat()} — {review.reason}"
            )
    else:
        lines.append("- None")
    lines.append("")
    return "\n".join(lines)
