"""P8L secret-safe factor comparison adoption summaries and exports."""

from __future__ import annotations

from typing import Any

from backend.backtest.factor_adoption_contracts import assert_comparison_persistable
from backend.backtest.factor_adoption_models import (
    FACTOR_ADOPTION_SCHEMA_VERSION,
    FactorComparisonReviewDecision,
    StoredFactorComparison,
)
from backend.backtest.factor_comparison_models import assert_factor_comparison_safe


def summarize_factor_comparison(stored: StoredFactorComparison) -> dict[str, Any]:
    evidence = stored.evidence
    revoked_ids = {item.adoption_id for item in stored.revocations}
    active = [
        adoption
        for adoption in stored.adoptions
        if adoption.adoption_id not in revoked_ids
    ]
    return {
        "comparison_id": evidence.comparison_id,
        "source_status": evidence.status.value,
        "comparison_status": stored.comparison_status.value,
        "seed_count": evidence.seed_count,
        "improved_seed_count": evidence.improved_seed_count,
        "improved_seed_ratio": str(evidence.improved_seed_ratio),
        "mean_oos_sharpe_delta": str(evidence.mean_oos_sharpe_delta),
        "mean_rank_ic_delta": str(evidence.mean_rank_ic_delta),
        "config_fingerprint": evidence.config_fingerprint,
        "improved_policy_fingerprint": evidence.improved_policy_fingerprint,
        "approved_count": sum(
            item.decision is FactorComparisonReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is FactorComparisonReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "adoption_count": len(stored.adoptions),
        "active_adoption_count": len(active),
        "active_adoption_id": active[0].adoption_id if len(active) == 1 else None,
        "analysis_only": True,
        "order_submission_allowed": False,
        "submitted": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }


def export_factor_adoption_json(stored: StoredFactorComparison) -> dict[str, Any]:
    assert_comparison_persistable(stored.evidence)
    payload = {
        "schema_version": FACTOR_ADOPTION_SCHEMA_VERSION,
        "summary": summarize_factor_comparison(stored),
        "factor_comparison_evidence": stored.evidence.model_dump(mode="json"),
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "adoptions": [item.model_dump(mode="json") for item in stored.adoptions],
        "revocations": [item.model_dump(mode="json") for item in stored.revocations],
        "persisted_at": stored.persisted_at.isoformat(),
        "analysis_only": True,
        "order_submission_allowed": False,
    }
    assert_factor_comparison_safe(payload)
    return payload


def render_factor_adoption_markdown(stored: StoredFactorComparison) -> str:
    export_factor_adoption_json(stored)
    summary = summarize_factor_comparison(stored)
    evidence = stored.evidence
    lines = [
        "# P8L Factor Scoring Adoption Review",
        "",
        f"- Comparison: `{evidence.comparison_id}`",
        f"- P8K source status: **{evidence.status.value}**",
        f"- P8L lifecycle status: **{stored.comparison_status.value}**",
        f"- Improved policy version: `{evidence.improved_policy.policy_version}`",
        f"- Improved policy fingerprint: `{evidence.improved_policy_fingerprint}`",
        f"- Seeds / improved: `{evidence.seed_count}` / `{evidence.improved_seed_count}`",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        f"- Adoptions / active: {summary['adoption_count']} / {summary['active_adoption_count']}",
        "- Analysis only: true",
        "- Order submission allowed: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Reviews",
        "",
    ]
    lines.extend(
        [
            f"- {item.decision.value} by {item.operator_name}: {item.reason}"
            for item in stored.reviews
        ]
        or ["- No operator review recorded."]
    )
    lines.extend(["", "## Adoption lifecycle", ""])
    revoked_ids = {item.adoption_id for item in stored.revocations}
    lines.extend(
        [
            f"- `{item.adoption_id}` policy `{item.policy_fingerprint}`: "
            f"{'REVOKED' if item.adoption_id in revoked_ids else 'ACTIVE'}"
            for item in stored.adoptions
        ]
        or ["- No adoption recorded."]
    )
    lines.extend(
        [
            "",
            "This record designates an audited policy fingerprint only and grants no order permission.",
            "",
        ]
    )
    return "\n".join(lines)


export_factor_comparison_review_json = export_factor_adoption_json
render_factor_comparison_review_markdown = render_factor_adoption_markdown
