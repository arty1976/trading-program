"""P8O secret-safe candidate shadow rollout review exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_safe,
)
from backend.portfolio.factor_candidate_shadow_persistence_contracts import (
    assert_rollout_review_only,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION,
    StoredCandidateShadowValidation,
)
from backend.portfolio.factor_candidate_shadow_review import (
    summarize_candidate_shadow_rollout,
)


def export_candidate_shadow_rollout_json(
    stored: StoredCandidateShadowValidation,
) -> dict[str, Any]:
    assert_rollout_review_only(stored)
    payload = {
        "schema_version": CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION,
        "summary": summarize_candidate_shadow_rollout(stored),
        "shadow_validation_evidence": stored.evidence.model_dump(mode="json"),
        "candidate_rows": [item.model_dump(mode="json") for item in stored.rows],
        "sector_shifts": [
            item.model_dump(mode="json") for item in stored.sector_shifts
        ],
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "rollout_policy": stored.rollout_policy.model_dump(mode="json"),
        "persisted_at": stored.persisted_at.isoformat(),
        "rollout_review_only": True,
        "candidate_ranking_apply_allowed": False,
        "target_weight_generation_allowed": False,
        "order_intent_generation_allowed": False,
        "order_submission_allowed": False,
    }
    assert_candidate_shadow_safe(payload)
    return payload


def render_candidate_shadow_rollout_markdown(
    stored: StoredCandidateShadowValidation,
) -> str:
    export_candidate_shadow_rollout_json(stored)
    summary = summarize_candidate_shadow_rollout(stored)
    lines = [
        "# P8O Candidate Shadow Persistence / Rollout Review",
        "",
        f"- Shadow validation: `{stored.evidence.validation_id}`",
        f"- P8N source status: **{stored.evidence.status.value}**",
        f"- P8O rollout status: **{stored.rollout_status.value}**",
        f"- Candidates / changed: `{stored.evidence.candidate_count}` / "
        f"`{stored.evidence.changed_symbol_count}`",
        f"- Top-{stored.evidence.top_n} overlap: `{stored.evidence.top_n_overlap}`",
        f"- Sector shift count: `{summary['sector_shift_count']}`",
        f"- Approved / rejected: `{summary['approved_count']}` / `{summary['rejected_count']}`",
        "- Candidate ranking apply allowed: false",
        "- Target weight generation allowed: false",
        "- Order intent generation allowed: false",
        "- Order submission allowed: false",
        "",
        "## Candidate movement",
        "",
        "| Symbol | Legacy rank | Adopted rank | Rank Δ | Movement |",
        "|---|---:|---:|---:|---|",
    ]
    lines.extend(
        f"| {row.symbol} | {row.legacy_rank} | {row.adopted_rank} | "
        f"{row.rank_delta} | {row.movement.value} |"
        for row in stored.rows
    )
    lines.extend(["", "## Reviews", ""])
    lines.extend(
        [
            f"- {item.decision.value} by {item.operator_name}: {item.reason}"
            for item in stored.reviews
        ]
        or ["- No operator review recorded."]
    )
    lines.extend(
        [
            "",
            f"Rollout reasons: {', '.join(stored.rollout_reason_codes)}",
            "",
            "This is rollout-review evidence only and grants no ranking or order permission.",
            "",
        ]
    )
    return "\n".join(lines)
