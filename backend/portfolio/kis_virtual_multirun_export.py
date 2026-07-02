"""Secret-safe P7J JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_multirun_persistence_contracts import assert_multirun_persistable
from backend.portfolio.kis_virtual_multirun_persistence_models import StoredMultirunReadiness
from backend.portfolio.kis_virtual_multirun_review import summarize_multirun_readiness
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


def export_multirun_readiness_json(stored: StoredMultirunReadiness) -> dict[str, Any]:
    assert_multirun_persistable(stored.evidence, stored.run_companions)
    payload = {
        "schema_version": "p7j.v1",
        "summary": summarize_multirun_readiness(stored),
        "readiness_evidence": stored.evidence.model_dump(mode="json"),
        "run_provenance": [
            {
                "item_index": index,
                "paper_run_id": item.promotion.paper_run_id,
                "promotion_id": item.promotion.promotion_id,
                "paper_session_id": item.promotion.paper_session_id,
                "batch_id": item.batch_id,
                "strategy_id": item.strategy_id,
                "run_fingerprint": item.promotion.output_fingerprint,
                "metric_companion_fingerprint": item.input_fingerprint,
            }
            for index, item in enumerate(sorted(stored.run_companions, key=lambda value: value.promotion.promotion_id))
        ],
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "revocations": [item.model_dump(mode="json") for item in stored.revocations],
        "superseded_by": stored.superseded_by.model_dump(mode="json") if stored.superseded_by else None,
        "supersedes": [item.model_dump(mode="json") for item in stored.supersedes],
        "policy_fingerprint": stored.policy_fingerprint,
        "metrics_fingerprint": stored.metrics_fingerprint,
        "persisted_at": stored.persisted_at.isoformat(),
        "order_submission_allowed": False,
    }
    assert_virtual_order_safe(payload)
    return payload


def render_multirun_readiness_markdown(stored: StoredMultirunReadiness) -> str:
    export_multirun_readiness_json(stored)
    summary = summarize_multirun_readiness(stored)
    lines = [
        "# KIS Virtual Multi-Run Readiness Review",
        "",
        f"- Readiness: `{stored.evidence.readiness_id}`",
        f"- P7I source status: **{stored.evidence.status.value}**",
        f"- P7J lifecycle status: **{stored.readiness_status.value}**",
        f"- Runs / sessions: {stored.evidence.metrics.run_count} / {stored.evidence.metrics.session_count}",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        f"- Revoked / superseded: {str(summary['revoked']).lower()} / {str(summary['superseded']).lower()}",
        "- Order submission allowed: false",
        "- Submitted: false",
        "- Order/signing/cash-order endpoints called: false",
        "- OMS submit attempted: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Run provenance",
        "",
    ]
    lines.extend(
        f"- `{item.promotion.paper_run_id}` / `{item.input_fingerprint}`"
        for item in sorted(stored.run_companions, key=lambda value: value.promotion.promotion_id)
    )
    lines.extend(["", "## Reviews", ""])
    lines.extend(
        [f"- {item.decision.value} by {item.operator_name}: {item.reason}" for item in stored.reviews]
        or ["- No operator review recorded."]
    )
    lines.append("")
    return "\n".join(lines)
