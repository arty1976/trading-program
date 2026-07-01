"""P7E operator-safe JSON/Markdown persistence audit export."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    evaluate_persisted_batch_readiness,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    StoredVirtualOrderBatch,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


class VirtualOrderBatchExportError(RuntimeError):
    """Raised when durable batch evidence cannot be exported safely."""


def export_persisted_batch_json(stored: StoredVirtualOrderBatch) -> dict[str, Any]:
    bundle = {
        "schema_version": "p7e.v1",
        "readiness_outcome": evaluate_persisted_batch_readiness(stored).value,
        "persisted_virtual_order_batch": stored.model_dump(mode="json"),
    }
    try:
        assert_virtual_order_safe(bundle)
    except ValueError as exc:
        raise VirtualOrderBatchExportError("P7E_BATCH_EXPORT_UNSAFE") from exc
    return bundle


def render_persisted_batch_markdown(stored: StoredVirtualOrderBatch) -> str:
    assert_virtual_order_safe(stored.model_dump(mode="json"))
    batch = stored.batch
    outcome = evaluate_persisted_batch_readiness(stored)
    lines = [
        "# KIS Virtual Order Batch Persistence Review",
        "",
        f"- Batch ID: `{batch.batch_id}`",
        f"- Source: {batch.source.value}",
        f"- P7D status/readiness: {batch.status.value} / {batch.readiness.value}",
        f"- P7E readiness: **{outcome.value}**",
        f"- Replay audit: {stored.replay_audit.status.value}",
        f"- Items: {len(batch.items)}",
        f"- Output fingerprint: `{batch.output_fingerprint}`",
        f"- Impact/replay fingerprint: `{batch.impact.impact_fingerprint}`",
        "- Submitted: false",
        "- Order/signing/cash-order endpoints called: false",
        "- OMS submit attempted: false",
        "",
        "## Reviews",
        "",
    ]
    if stored.reviews:
        for review in stored.reviews:
            lines.append(
                f"- [{review.decision.value}] {review.operator_name} "
                f"@ {review.reviewed_at.isoformat()} — {review.reason}"
            )
    else:
        lines.append("- None")
    lines.append("")
    return "\n".join(lines)
