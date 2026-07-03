from __future__ import annotations

from datetime import timedelta

from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
    factor_candidate_shadow_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutStatus,
    StoredCandidateShadowValidation,
    candidate_shadow_rows,
    candidate_shadow_sector_shifts,
)
from backend.tests.p8o_fixtures import P8O_NOW, permissive_policy


def clone_shadow_evidence(
    evidence: FactorCandidateShadowEvidence,
    *,
    index: int,
    policy_fingerprint: str | None = None,
    adoption_id: str | None = None,
) -> FactorCandidateShadowEvidence:
    payload = evidence.model_dump(mode="python")
    payload["validation_id"] = f"p8p-shadow-{index:03d}"
    payload["as_of_date"] = evidence.as_of_date + timedelta(days=index)
    if policy_fingerprint is not None:
        payload["policy_fingerprint"] = policy_fingerprint
    if adoption_id is not None:
        payload["adoption_id"] = adoption_id
    payload.pop("output_fingerprint", None)
    payload["output_fingerprint"] = factor_candidate_shadow_fingerprint(payload)
    return FactorCandidateShadowEvidence.model_validate(payload)


def stored_window(
    evidence: FactorCandidateShadowEvidence,
    count: int,
    *,
    rollout_status: CandidateShadowRolloutStatus = (
        CandidateShadowRolloutStatus.ROLLOUT_REVIEW_CANDIDATE
    ),
    policy_fingerprints: list[str] | None = None,
    adoption_ids: list[str] | None = None,
) -> list[StoredCandidateShadowValidation]:
    result: list[StoredCandidateShadowValidation] = []
    for index in range(count):
        cloned = clone_shadow_evidence(
            evidence,
            index=index,
            policy_fingerprint=(
                policy_fingerprints[index] if policy_fingerprints is not None else None
            ),
            adoption_id=(adoption_ids[index] if adoption_ids is not None else None),
        )
        result.append(
            StoredCandidateShadowValidation(
                evidence=cloned,
                rows=candidate_shadow_rows(cloned),
                sector_shifts=candidate_shadow_sector_shifts(cloned),
                reviews=[],
                rollout_policy=permissive_policy(),
                rollout_status=rollout_status,
                rollout_reason_codes=["P8O_ROLLOUT_CRITERIA_PASSED"],
                persisted_at=P8O_NOW + timedelta(days=index),
            )
        )
    return result


def permissive_multiday_config(evidence, *, count: int, **updates):
    from backend.portfolio.factor_candidate_shadow_multiday_models import (
        CandidateShadowMultidayAggregationConfig,
    )

    payload = {
        "start_date": evidence.as_of_date,
        "end_date": evidence.as_of_date + timedelta(days=max(count - 1, 0)),
        "min_validation_days": max(count, 1),
        "min_rollout_candidate_ratio": "0",
        "min_mean_top_n_overlap_ratio": "0",
        "min_worst_top_n_overlap_ratio": "0",
        "max_mean_rank_delta": "999",
        "max_worst_rank_delta": "999",
        "max_mean_top_n_drift_ratio": "1",
        "max_worst_top_n_drift_ratio": "1",
        "max_sector_shift_days_ratio": "1",
        "max_churn_ratio": "1",
        "max_outlier_day_ratio": "1",
    }
    payload.update(updates)
    return CandidateShadowMultidayAggregationConfig.model_validate(payload)
