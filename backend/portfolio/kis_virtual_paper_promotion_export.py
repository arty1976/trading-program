"""P7H secret-safe JSON and Markdown promotion exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_paper_promotion_contracts import (
    assert_paper_run_promotion_evidence_safe,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionReview,
)
from backend.portfolio.kis_virtual_paper_promotion_review import (
    summarize_paper_run_reviews,
)


def export_paper_run_promotion_json(
    evidence: PaperRunPromotionEvidence,
    reviews: list[PaperRunPromotionReview],
) -> dict[str, Any]:
    assert_paper_run_promotion_evidence_safe(evidence)
    bundle = {
        "schema_version": evidence.schema_version,
        "promotion_evidence": evidence.model_dump(mode="json"),
        "reviews": [review.model_dump(mode="json") for review in reviews],
        "review_summary": summarize_paper_run_reviews(evidence, reviews),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_paper_run_promotion_markdown(
    evidence: PaperRunPromotionEvidence,
    reviews: list[PaperRunPromotionReview],
) -> str:
    export_paper_run_promotion_json(evidence, reviews)
    summary = summarize_paper_run_reviews(evidence, reviews)
    lines = [
        "# KIS Virtual Paper Run Promotion Review",
        "",
        f"- Promotion: `{evidence.promotion_id}`",
        f"- Paper run: `{evidence.paper_run_id}`",
        f"- Execution plan: `{evidence.execution_plan_id}`",
        f"- Paper session: `{evidence.paper_session_id}`",
        f"- Readiness: **{evidence.status.value}**",
        f"- Paper run status: {evidence.paper_run_status.value}",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        f"- Ledger/replay fingerprint: `{evidence.ledger_fingerprint}`",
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
    lines.extend(["", "## Reviews", ""])
    if reviews:
        lines.extend(
            f"- {review.decision.value} by {review.operator_name}: {review.reason}"
            for review in reviews
        )
    else:
        lines.append("- No operator review recorded.")
    lines.append("")
    return "\n".join(lines)
