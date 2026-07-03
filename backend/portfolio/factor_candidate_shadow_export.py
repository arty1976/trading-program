"""P8O secret-safe JSON/Markdown exports for stored candidate shadow evidence."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_evidence_safe,
    export_candidate_shadow_json,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
    StoredCandidateShadowEvidence,
)


class CandidateShadowExportError(RuntimeError):
    """Raised when P8O export payloads are unsafe."""


def export_stored_candidate_shadow_json(
    stored: StoredCandidateShadowEvidence,
) -> dict[str, Any]:
    try:
        assert_candidate_shadow_evidence_safe(stored.evidence)
    except Exception as exc:
        raise CandidateShadowExportError("P8O_EXPORT_UNSAFE") from exc
    payload = export_candidate_shadow_json(stored.evidence)
    payload["candidate_shadow_persistence"] = {
        "evidence_status": stored.evidence_status.value,
        "review_count": len(stored.reviews),
        "reviews": [
            {
                "review_id": r.review_id,
                "operator_name": r.operator_name,
                "decision": r.decision.value,
                "reason": r.reason,
                "reviewed_at": r.reviewed_at.isoformat(),
            }
            for r in stored.reviews
        ],
        "persisted_at": stored.persisted_at.isoformat(),
    }
    return payload


def render_stored_candidate_shadow_markdown(
    stored: StoredCandidateShadowEvidence,
) -> str:
    export_stored_candidate_shadow_json(stored)
    evidence = stored.evidence
    lines = [
        "# P8O Candidate Shadow Persistence Rollout Review",
        "",
        f"- Validation: `{evidence.validation_id}`",
        f"- Source status: **{evidence.status.value}**",
        f"- Evidence status: **{stored.evidence_status.value}**",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        f"- As-of date: `{evidence.as_of_date}`",
        f"- Candidate count: `{evidence.candidate_count}`",
        f"- Changed symbols: `{evidence.changed_symbol_count}`",
        f"- Top-{evidence.top_n} overlap: `{evidence.top_n_overlap}`",
        f"- Missing factors: `{evidence.missing_factor_count}`",
        f"- Min cross-section: **{evidence.min_cross_section_status.value}**",
        f"- Sector distribution shift: `{evidence.sector_distribution_shift}`",
        f"- Network calls: `{evidence.network_calls}`",
        f"- Submitted: `{str(evidence.submitted).lower()}`",
        "",
        "## Reviews",
        "",
    ]
    if stored.reviews:
        for review in stored.reviews:
            lines.append(
                f"- `{review.review_id}`: **{review.decision.value}** "
                f"by {review.operator_name} — {review.reason}"
            )
    else:
        lines.append("- No reviews yet")
    lines.extend(
        [
            "",
            "## Per-symbol metrics",
            "",
            "| Symbol | Legacy | Adopted | Score Δ | Legacy rank | Adopted rank | Rank Δ |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    lines.extend(
        f"| {m.symbol} | {m.legacy_score} | {m.adopted_score} | "
        f"{m.score_delta} | {m.legacy_rank} | {m.adopted_rank} | "
        f"{m.rank_delta} |"
        for m in evidence.symbol_metrics
    )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "ROLLOUT_REVIEW_CANDIDATE does NOT grant candidate ranking "
            "replacement authority. This report is analysis-only evidence.",
            "",
        ]
    )
    return "\n".join(lines)
