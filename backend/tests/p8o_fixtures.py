from __future__ import annotations

from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowRolloutPolicy,
)
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.tests.p8n_fixtures import (
    P8M_NOW,
    hook_config,
    make_active_adoption,
    p5c_candidates,
    sector_map,
)


P8O_NOW = P8M_NOW


async def shadow_evidence(session, *, with_sectors: bool = True):
    adoption = await make_active_adoption(session)
    result = await run_p5c_candidate_shadow_validation(
        hook_config(
            validation_id="p8o-shadow-validation",
            apply_active_adoption=True,
            expected_adoption_id=adoption.adoption_id,
            expected_policy_fingerprint=adoption.policy_fingerprint,
        ),
        p5c_candidates(),
        session=session,
        now=P8O_NOW,
        sector_by_symbol=sector_map() if with_sectors else None,
        top_n=3,
    )
    return result.evidence


async def legacy_evidence():
    return (
        await run_p5c_candidate_shadow_validation(
            hook_config(validation_id="p8o-legacy-validation"),
            p5c_candidates(),
            now=P8O_NOW,
            sector_by_symbol=sector_map(),
            top_n=3,
        )
    ).evidence


async def fail_evidence():
    return (
        await run_p5c_candidate_shadow_validation(
            hook_config(
                validation_id="p8o-fail-validation", min_cross_section=20
            ),
            p5c_candidates(),
            now=P8O_NOW,
            top_n=3,
        )
    ).evidence


async def not_ready_evidence(session):
    return (
        await run_p5c_candidate_shadow_validation(
            hook_config(
                validation_id="p8o-not-ready-validation",
                apply_active_adoption=True,
            ),
            p5c_candidates(),
            session=session,
            now=P8O_NOW,
            top_n=3,
        )
    ).evidence


def permissive_policy(**updates) -> CandidateShadowRolloutPolicy:
    payload = {
        "max_allowed_top_n_drift_ratio": "1",
        "max_allowed_mean_rank_delta": "10",
        "max_allowed_max_rank_delta": 10,
        "max_allowed_sector_shift_count": 10,
        "min_top_n_overlap_ratio": "0",
        "allow_sector_shift_without_sector_data": False,
        "require_operator_review": True,
    }
    payload.update(updates)
    return CandidateShadowRolloutPolicy.model_validate(payload)


__all__ = [
    "P8O_NOW",
    "fail_evidence",
    "legacy_evidence",
    "not_ready_evidence",
    "permissive_policy",
    "shadow_evidence",
]
