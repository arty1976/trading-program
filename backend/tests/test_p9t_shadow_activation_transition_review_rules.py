from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
    ShadowActivationTransitionReview,
    ShadowActivationTransitionReviewDecision,
    shadow_activation_transition_review_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_review_rules import (
    derive_shadow_activation_close_status,
)
from backend.tests.p9t_fixtures import (
    REVIEWER_PRINCIPAL,
    applied_context_p9t,
    blocked_context_p9t,
)


pytestmark = pytest.mark.asyncio

KST = ZoneInfo("Asia/Seoul")

CLOSED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
BLOCKED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED
DISPUTED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED

READY = ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
READINESS_BLOCKED = ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED
READINESS_DISPUTED = (
    ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_DISPUTED
)


def _review(decision: ShadowActivationTransitionReviewDecision):
    payload = {
        "apply_id": "SATE-" + "a" * 24,
        "reviewer_principal_id": REVIEWER_PRINCIPAL,
        "decision": decision.value,
        "reason": "reviewed",
        "reviewed_at": datetime(2026, 7, 9, 5, 0, tzinfo=KST),
    }
    return ShadowActivationTransitionReview(
        review_id="SATR-" + shadow_activation_transition_review_fingerprint(payload)[:24],
        **payload,
    )


def _derive(evidence, *, reviews=None, **overrides):
    kwargs = dict(
        readiness_current_status=READY,
        authorization_revoked_after_apply=False,
        replay_verified=True,
        live_chain_consistent=True,
    )
    kwargs.update(overrides)
    return derive_shadow_activation_close_status(evidence, reviews or [], **kwargs)


async def test_clean_apply_closes(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert _derive(ctx.evidence) is CLOSED


async def test_blocked_source_status_blocks(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await blocked_context_p9t(session, tmp_path)

    assert _derive(ctx.evidence) is BLOCKED


async def test_replay_failure_blocks(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert _derive(ctx.evidence, replay_verified=False) is BLOCKED


async def test_live_fork_blocks(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert _derive(ctx.evidence, live_chain_consistent=False) is BLOCKED


async def test_missing_readiness_blocks(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert _derive(ctx.evidence, readiness_current_status=None) is BLOCKED
    assert (
        _derive(ctx.evidence, readiness_current_status=READINESS_BLOCKED) is BLOCKED
    )


async def test_post_apply_revocation_disputes(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert (
        _derive(ctx.evidence, authorization_revoked_after_apply=True) is DISPUTED
    )


async def test_readiness_dispute_disputes(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    assert (
        _derive(ctx.evidence, readiness_current_status=READINESS_DISPUTED) is DISPUTED
    )


async def test_dispute_review_wins_over_ack(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    reviews = [
        _review(ShadowActivationTransitionReviewDecision.ACK),
        _review(ShadowActivationTransitionReviewDecision.DISPUTE),
    ]
    status = derive_shadow_activation_close_status(
        ctx.evidence,
        reviews,
        readiness_current_status=READY,
    )
    assert status is DISPUTED


async def test_ack_alone_leaves_it_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    status = derive_shadow_activation_close_status(
        ctx.evidence,
        [_review(ShadowActivationTransitionReviewDecision.ACK)],
        readiness_current_status=READY,
    )
    assert status is CLOSED


async def test_dispute_never_overrides_a_block(p9t_database, tmp_path):
    """Structural corruption is BLOCKED, and operator judgment cannot soften it."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    status = derive_shadow_activation_close_status(
        ctx.evidence,
        [_review(ShadowActivationTransitionReviewDecision.DISPUTE)],
        readiness_current_status=READY,
        replay_verified=False,
    )
    assert status is BLOCKED


async def test_ack_never_overrides_a_dispute(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)

    status = derive_shadow_activation_close_status(
        ctx.evidence,
        [_review(ShadowActivationTransitionReviewDecision.ACK)],
        readiness_current_status=READY,
        authorization_revoked_after_apply=True,
    )
    assert status is DISPUTED
