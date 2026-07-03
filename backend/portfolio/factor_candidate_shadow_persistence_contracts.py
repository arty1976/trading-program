"""P8O fail-closed persistence and replay contracts."""

from __future__ import annotations

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_evidence_safe,
)
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowSectorShift,
    CandidateShadowStoredRow,
    StoredCandidateShadowValidation,
    candidate_shadow_rows,
    candidate_shadow_sector_shifts,
    candidate_shadow_summary_columns,
)


class CandidateShadowPersistenceContractError(RuntimeError):
    """Raised when persisted P8O evidence is unsafe or inconsistent."""


def assert_candidate_shadow_persistable(
    evidence: FactorCandidateShadowEvidence,
    *,
    expected_rows: list[CandidateShadowStoredRow] | None = None,
    expected_sector_shifts: list[CandidateShadowSectorShift] | None = None,
) -> tuple[list[CandidateShadowStoredRow], list[CandidateShadowSectorShift]]:
    try:
        assert_candidate_shadow_evidence_safe(evidence)
        validated = FactorCandidateShadowEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        rows = candidate_shadow_rows(validated)
        shifts = candidate_shadow_sector_shifts(validated)
        columns = candidate_shadow_summary_columns(validated)
        if columns["candidate_count"] != validated.candidate_count:
            raise ValueError("candidate count mismatch")
        if columns["changed_symbol_count"] != validated.changed_symbol_count:
            raise ValueError("changed symbol count mismatch")
        if columns["top_n_overlap_count"] != validated.top_n_overlap:
            raise ValueError("top-N overlap mismatch")
        derived_shift = (
            {item.sector: item.count_delta for item in shifts}
            if validated.sector_distribution_shift is not None
            else None
        )
        if derived_shift != validated.sector_distribution_shift:
            raise ValueError("sector distribution shift mismatch")
        if expected_rows is not None and rows != expected_rows:
            raise ValueError("candidate row replay mismatch")
        if expected_sector_shifts is not None and shifts != expected_sector_shifts:
            raise ValueError("sector shift replay mismatch")
    except Exception as exc:
        raise CandidateShadowPersistenceContractError(
            "P8O_SHADOW_EVIDENCE_UNSAFE_OR_MISMATCH"
        ) from exc
    return rows, shifts


def assert_rollout_review_only(stored: StoredCandidateShadowValidation) -> None:
    assert_candidate_shadow_persistable(
        stored.evidence,
        expected_rows=stored.rows,
        expected_sector_shifts=stored.sector_shifts,
    )
    if stored.candidate_ranking_apply_allowed:
        raise CandidateShadowPersistenceContractError("P8O_RANKING_APPLY_FORBIDDEN")
    if stored.target_weight_generation_allowed:
        raise CandidateShadowPersistenceContractError("P8O_TARGET_WEIGHT_FORBIDDEN")
    if stored.order_intent_generation_allowed:
        raise CandidateShadowPersistenceContractError("P8O_ORDER_INTENT_FORBIDDEN")
