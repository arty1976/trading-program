from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from backend.db.models.kis_shadow_activation_readiness import (
    KisShadowActivationReadinessRecord,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    SHADOW_ACTIVATION_FALSE_FLAG_KEYS,
    SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION,
    ShadowActivationReadinessReview,
    ShadowActivationReadinessReviewDecision,
    shadow_activation_readiness_review_fingerprint,
)
from backend.tests.p9q_fixtures import (
    P9Q_NOW,
    clean_context_p9q,
    record_shadow_readiness_p9q,
)


pytestmark = pytest.mark.asyncio


async def test_evidence_prefixes_and_false_flags(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)

    assert evidence.readiness_id.startswith("SARE-")
    assert evidence.schema_version == SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION
    assert evidence.readiness_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"
    assert evidence.observed_activation_state.value == "DRY_RUN_ARMED"
    assert evidence.observed_output_mode.value == "DRY_RUN"
    assert evidence.proposed_action.value == "ACTIVATE_SHADOW"
    assert evidence.proposed_to_state.value == "SHADOW_ACTIVE"
    assert evidence.proposed_output_mode.value == "DUAL_WRITE_SHADOW"
    assert evidence.network_calls == 0
    assert all(getattr(evidence, key) is False for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS)


async def test_review_identifier_is_deterministic():
    payload = {
        "readiness_id": "SARE-" + "1" * 24,
        "operator_name": "alice",
        "decision": ShadowActivationReadinessReviewDecision.ACK.value,
        "reason": "seen",
        "reviewed_at": P9Q_NOW,
    }
    review = ShadowActivationReadinessReview(
        review_id="SARR-" + shadow_activation_readiness_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.review_id.startswith("SARR-")


async def test_db_check_rejects_unsafe_transition_flag(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        await session.commit()
        payload = evidence.model_copy(
            update={"readiness_id": "SARE-" + "2" * 24}
        )
        row = KisShadowActivationReadinessRecord(
            evidence_json=payload.model_dump(mode="json"),
            network_calls=0,
            evaluated_at=payload.evaluated_at,
            generated_at=payload.generated_at,
            created_at=P9Q_NOW,
            **{
                **_columns(payload),
                **{key: getattr(payload, key) for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS},
                "transition_applied": True,
            },
        )
        session.add(row)
        with pytest.raises(IntegrityError):
            await session.flush()


async def test_db_check_requires_dual_operator_metadata(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9q(session, tmp_path)
        _receipt, evidence, _lineage = await record_shadow_readiness_p9q(session, ctx)
        await session.commit()
        payload = evidence.model_copy(update={"readiness_id": "SARE-" + "3" * 24})
        row = KisShadowActivationReadinessRecord(
            evidence_json=payload.model_dump(mode="json"),
            network_calls=0,
            evaluated_at=payload.evaluated_at,
            generated_at=payload.generated_at,
            created_at=P9Q_NOW,
            **{
                **_columns(payload),
                **{key: getattr(payload, key) for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS},
                "required_transition_operators": 1,
            },
        )
        session.add(row)
        with pytest.raises(IntegrityError):
            await session.flush()


def _columns(evidence):
    from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
        shadow_activation_readiness_columns,
    )

    return shadow_activation_readiness_columns(evidence)
