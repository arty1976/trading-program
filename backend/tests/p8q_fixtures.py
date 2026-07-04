from __future__ import annotations

from datetime import date, timedelta

from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanConfig,
)
from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayEvidence,
    CandidateShadowMultidayStatus,
    candidate_shadow_multiday_fingerprint,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import permissive_multiday_config, stored_window


async def canary_source(database) -> CandidateShadowMultidayEvidence:
    async with database["factory"]() as session:
        base = await shadow_evidence(session)
    return build_candidate_shadow_multiday_evidence(
        stored_window(base, 2),
        permissive_multiday_config(base, count=2),
        now=P8O_NOW,
    )


def source_with_status(
    source: CandidateShadowMultidayEvidence,
    status: CandidateShadowMultidayStatus,
) -> CandidateShadowMultidayEvidence:
    payload = source.model_dump(mode="python")
    payload["status"] = status.value
    payload["reason_codes"] = [f"P8P_TEST_{status.value}"]
    for key in ("aggregation_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    fingerprint = candidate_shadow_multiday_fingerprint(payload)
    return CandidateShadowMultidayEvidence(
        aggregation_id="CSMR-" + fingerprint[:24],
        generated_at=source.generated_at,
        output_fingerprint=fingerprint,
        **payload,
    )


def canary_config(source: CandidateShadowMultidayEvidence, **updates):
    payload = {
        "source_aggregation_id": source.aggregation_id,
        "canary_start_date": date(2026, 8, 1),
        "canary_end_date": date(2026, 8, 20),
        "expected_p8p_output_fingerprint": source.output_fingerprint,
        "expected_policy_fingerprint": source.unique_policy_fingerprints[0],
        "expected_adoption_id": source.unique_adoption_ids[0],
    }
    payload.update(updates)
    return CandidateScoringCanaryPlanConfig.model_validate(payload)
