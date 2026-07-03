from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceReceipt,
)
from backend.tests.p8n_fixtures import (
    P8M_AS_OF,
    P8M_NOW,
    hook_config,
    make_active_adoption,
    p5c_candidates,
    sector_map,
)


P8O_NOW = datetime(2026, 7, 4, 10, 0, tzinfo=ZoneInfo("Asia/Seoul"))


async def shadow_validated_evidence(session) -> FactorCandidateShadowEvidence:
    """Run P8N shadow validation in SHADOW_VALIDATED mode."""
    candidates = p5c_candidates()
    adoption = await make_active_adoption(session)
    result = await run_p5c_candidate_shadow_validation(
        hook_config(
            apply_active_adoption=True,
            expected_adoption_id=adoption.adoption_id,
            expected_policy_fingerprint=adoption.policy_fingerprint,
        ),
        candidates,
        session=session,
        now=P8M_NOW,
        sector_by_symbol=sector_map(),
        top_n=3,
    )
    return result.evidence


async def legacy_used_evidence() -> FactorCandidateShadowEvidence:
    """Run P8N shadow validation in LEGACY_USED mode (flag off)."""
    candidates = p5c_candidates()
    result = await run_p5c_candidate_shadow_validation(
        hook_config(),
        candidates,
        now=P8M_NOW,
        sector_by_symbol=sector_map(),
    )
    return result.evidence


async def record_shadow_evidence(
    session, evidence: FactorCandidateShadowEvidence
) -> CandidateShadowPersistenceReceipt:
    repository = CandidateShadowRepository(session)
    receipt = await repository.record_evidence(evidence, now=P8O_NOW)
    await session.flush()
    return receipt


__all__ = [
    "P8O_NOW",
    "legacy_used_evidence",
    "record_shadow_evidence",
    "shadow_validated_evidence",
]
