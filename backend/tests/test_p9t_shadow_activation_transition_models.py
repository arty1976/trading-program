from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from pydantic import ValidationError

from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ACTIVATE_SHADOW_FALSE_FLAG_KEYS,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_contracts import (
    ShadowActivationTransitionPersistenceContractError,
    assert_shadow_activation_payload_safe,
    assert_shadow_activation_transition_closed,
    assert_shadow_activation_transition_persistable,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION,
    ShadowActivationTransitionReview,
    ShadowActivationTransitionReviewDecision,
    authorization_snapshot_prefix_length,
    derive_authorization_snapshot_facts,
    shadow_activation_transition_review_fingerprint,
)
from backend.tests.p9t_fixtures import (
    P9T_AFTER_TTL,
    P9T_NOW,
    REVIEWER_PRINCIPAL,
    applied_context_p9t,
    blocked_context_p9t,
    get_p9t,
    record_p9t,
)


pytestmark = pytest.mark.asyncio

KST = ZoneInfo("Asia/Seoul")


def _review(**overrides) -> ShadowActivationTransitionReview:
    payload = {
        "apply_id": "SATE-" + "a" * 24,
        "reviewer_principal_id": REVIEWER_PRINCIPAL,
        "decision": ShadowActivationTransitionReviewDecision.ACK.value,
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 9, 5, 0, tzinfo=KST),
        **overrides,
    }
    return ShadowActivationTransitionReview(
        review_id="SATR-" + shadow_activation_transition_review_fingerprint(payload)[:24],
        **payload,
    )


async def test_review_identifier_and_schema():
    review = _review()
    assert review.review_id.startswith("SATR-")
    assert review.schema_version == (
        SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    )
    assert review.decision is ShadowActivationTransitionReviewDecision.ACK


async def test_review_rejects_a_tampered_identifier():
    review = _review()
    with pytest.raises(ValidationError):
        ShadowActivationTransitionReview.model_validate(
            {**review.model_dump(mode="python"), "review_id": "SATR-" + "9" * 24}
        )


async def test_review_requires_an_aware_timestamp():
    with pytest.raises(ValidationError):
        _review(reviewed_at=datetime(2026, 7, 9, 5, 0))


async def test_review_requires_a_reviewer_principal():
    with pytest.raises(ValidationError):
        _review(reviewer_principal_id="   ")


async def test_applied_evidence_is_persistable(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert_shadow_activation_transition_persistable(ctx.evidence)


async def test_blocked_evidence_is_persistable_with_a_foreign_principal(
    p9t_database, tmp_path
):
    """A blocked apply may name a different principal -- that is why it blocked."""
    async with p9t_database["factory"]() as session:
        ctx = await blocked_context_p9t(session, tmp_path)

    assert ctx.evidence.apply_operator_principal_id != (
        ctx.evidence.designated_operator_principal_id
    )
    assert_shadow_activation_transition_persistable(ctx.evidence)


@pytest.mark.parametrize("flag", ACTIVATE_SHADOW_FALSE_FLAG_KEYS)
async def test_safety_field_tampering_fails_closed(p9t_database, tmp_path, flag):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        forged = ctx.evidence.model_copy(update={flag: True})

    with pytest.raises(ShadowActivationTransitionPersistenceContractError):
        assert_shadow_activation_transition_persistable(forged)


async def test_evidence_fingerprint_tampering_fails_closed(p9t_database, tmp_path):
    """The model validator catches the bad hash first; either way it fails closed."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        forged = ctx.evidence.model_copy(update={"output_fingerprint": "0" * 64})

    with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
        assert_shadow_activation_transition_persistable(forged)

    assert str(excinfo.value) in (
        "P9T_EVIDENCE_UNSAFE",
        "P9T_EVIDENCE_FINGERPRINT_MISMATCH",
    )


async def test_snapshot_prefix_length_is_deterministic(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    prefix = authorization_snapshot_prefix_length(
        ctx.evidence, ctx.authorization_lineage
    )
    assert prefix == 2

    facts = derive_authorization_snapshot_facts(
        ctx.evidence, ctx.authorization_lineage, now=P9T_NOW
    )
    assert facts.snapshot_prefix_length == 2
    assert facts.post_apply_action_count == 0
    assert facts.revoked_after_apply is False
    assert facts.authorization_expired_after_apply is False


async def test_post_apply_expiry_is_derived_at_read_time(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    early = derive_authorization_snapshot_facts(
        ctx.evidence, ctx.authorization_lineage, now=P9T_NOW
    )
    late = derive_authorization_snapshot_facts(
        ctx.evidence, ctx.authorization_lineage, now=P9T_AFTER_TTL
    )
    assert early.authorization_expired_after_apply is False
    assert late.authorization_expired_after_apply is True


async def test_closed_guard_accepts_only_a_closed_apply(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)
        assert_shadow_activation_transition_closed(stored)

        blocked_ctx = await blocked_context_p9t(session, tmp_path / "blocked")
        await record_p9t(session, blocked_ctx)
        blocked_stored = await get_p9t(session, blocked_ctx)

    with pytest.raises(ShadowActivationTransitionPersistenceContractError) as excinfo:
        assert_shadow_activation_transition_closed(blocked_stored)

    assert "P9T_NOT_CLOSED" in str(excinfo.value)


async def test_nested_unsafe_permission_is_rejected_recursively():
    payload = {"apply": {"nested": [{"deep": {"adopted_ranking_authoritative": True}}]}}
    with pytest.raises(ShadowActivationTransitionPersistenceContractError):
        assert_shadow_activation_payload_safe(payload)


async def test_nested_secret_is_rejected():
    payload = {"apply": {"nested": {"app_secret": "abcd1234"}}}
    with pytest.raises(ShadowActivationTransitionPersistenceContractError):
        assert_shadow_activation_payload_safe(payload)
