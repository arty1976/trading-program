"""P8N no-submit contracts and secret-safe shadow evidence exports."""

from __future__ import annotations

from typing import Any

from backend.backtest.models import assert_backtest_safe
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
    factor_candidate_shadow_fingerprint,
)


class FactorCandidateShadowContractError(RuntimeError):
    """Raised when P8N evidence violates safety or replay contracts."""


def assert_candidate_shadow_safe(value: Any, *, path: str = "root") -> None:
    try:
        assert_backtest_safe(value, path=path)
    except Exception as exc:
        raise FactorCandidateShadowContractError("P8N_UNSAFE_PAYLOAD") from exc


def assert_candidate_shadow_evidence_safe(
    evidence: FactorCandidateShadowEvidence,
) -> None:
    try:
        validated = FactorCandidateShadowEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_candidate_shadow_safe(validated.model_dump(mode="json"))
    except FactorCandidateShadowContractError:
        raise
    except Exception as exc:
        raise FactorCandidateShadowContractError("P8N_EVIDENCE_UNSAFE") from exc
    if factor_candidate_shadow_fingerprint(evidence) != evidence.output_fingerprint:
        raise FactorCandidateShadowContractError("P8N_OUTPUT_FINGERPRINT_MISMATCH")


def export_candidate_shadow_json(
    evidence: FactorCandidateShadowEvidence,
) -> dict[str, Any]:
    assert_candidate_shadow_evidence_safe(evidence)
    payload = {"factor_candidate_shadow_validation": evidence.model_dump(mode="json")}
    assert_candidate_shadow_safe(payload)
    return payload


def render_candidate_shadow_markdown(evidence: FactorCandidateShadowEvidence) -> str:
    export_candidate_shadow_json(evidence)
    lines = [
        "# P8N P5C Candidate Shadow Validation",
        "",
        f"- Validation: `{evidence.validation_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Adoption: `{evidence.adoption_id or 'NONE'}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint or 'NONE'}`",
        f"- Candidate count: `{evidence.candidate_count}`",
        f"- Changed symbols: `{evidence.changed_symbol_count}`",
        f"- Top-{evidence.top_n} overlap: `{evidence.top_n_overlap}`",
        f"- Missing factors: `{evidence.missing_factor_count}`",
        f"- Min cross-section: **{evidence.min_cross_section_status.value}**",
        f"- Sector distribution shift: `{evidence.sector_distribution_shift}`",
        "- Legacy P5C candidates preserved: true",
        "- Shadow only: true",
        "- Order submission allowed: false",
        f"- Network calls: `{evidence.network_calls}`",
        "",
        "| Symbol | Legacy | Adopted | Score Δ | Legacy rank | Adopted rank | Rank Δ |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    lines.extend(
        f"| {item.symbol} | {item.legacy_score} | {item.adopted_score} | "
        f"{item.score_delta} | {item.legacy_rank} | {item.adopted_rank} | "
        f"{item.rank_delta} |"
        for item in evidence.symbol_metrics
    )
    lines.extend(
        [
            "",
            f"Reason codes: {', '.join(evidence.reason_codes)}",
            "",
            "This validation is shadow-only and grants no order permission.",
            "",
        ]
    )
    return "\n".join(lines)
