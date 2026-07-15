from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_shadow_activation_transition import (
    KisShadowActivationGovernanceProofRecord as ProofRow,
    KisShadowActivationTransitionApplyRecord as ApplyRow,
    KisShadowActivationTransitionLineageRecord as LineageRow,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
    ShadowActivationTransitionReviewDecision,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
    ShadowActivationTransitionRepositoryError,
)
from backend.tests.p9t_fixtures import (
    DESIGNATED_OPERATOR,
    P9T_NOW,
    REVIEWER_PRINCIPAL,
    applied_context_p9t,
    blocked_context_p9t,
    dispute_readiness,
    get_p9t,
    record_p9t,
    withdraw_authorization_after_apply,
)


pytestmark = pytest.mark.asyncio

CLOSED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED
BLOCKED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED
DISPUTED = ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED


async def test_applied_apply_persists_and_closes(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        receipt = await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    assert receipt.stored is True
    assert receipt.idempotent is False
    assert receipt.source_status == "SHADOW_ACTIVATION_APPLIED"
    assert receipt.transition_lineage_row_count == len(ctx.transition_lineage)
    assert receipt.authorization_lineage_row_count == len(ctx.authorization_lineage)
    assert receipt.governance_proof_stored is True

    assert stored.evidence_status is CLOSED
    assert stored.evidence.activate_shadow_applied is True
    assert stored.evidence.applied_transition_id == ctx.transition.transition_id
    assert stored.governance_proof is not None
    assert (
        stored.governance_proof.designated_operator_principal_id == DESIGNATED_OPERATOR
    )
    assert stored.readiness_current_status.value == "SHADOW_ACTIVATION_READY_CANDIDATE"


async def test_blocked_apply_persists_without_a_fabricated_crat(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await blocked_context_p9t(session, tmp_path)
        receipt = await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    assert receipt.source_status == "SHADOW_ACTIVATION_APPLY_BLOCKED"
    assert receipt.governance_proof_stored is False
    assert stored.evidence_status is BLOCKED
    assert stored.evidence.applied_transition_id is None
    assert stored.evidence.transition_applied is False
    assert stored.evidence.activate_shadow_applied is False
    assert stored.evidence.shadow_active is False
    assert stored.governance_proof is None


async def test_identical_record_is_idempotent(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        first = await record_p9t(session, ctx)
        second = await record_p9t(session, ctx)
        rows = (
            (await session.execute(select(ApplyRow))).scalars().all()
        )

    assert first.stored is True
    assert second.stored is False
    assert second.idempotent is True
    assert len(rows) == 1


async def test_conflicting_duplicate_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == ctx.apply_id)
            .values(output_fingerprint="0" * 64)
        )
        with pytest.raises(ShadowActivationTransitionRepositoryError) as excinfo:
            await record_p9t(session, ctx)

    assert "P9T_APPLY_FINGERPRINT_CONFLICT" in str(excinfo.value)


async def test_evidence_column_mismatch_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == ctx.apply_id)
            .values(readiness_fingerprint="0" * 64)
        )
        with pytest.raises(ShadowActivationTransitionRepositoryError) as excinfo:
            await get_p9t(session, ctx)

    assert "P9T_APPLY_REPLAY_MISMATCH" in str(excinfo.value)


async def test_lineage_tampering_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        await session.execute(
            update(LineageRow)
            .where(
                LineageRow.apply_id == ctx.apply_id,
                LineageRow.transition_id == ctx.transition.transition_id,
            )
            .values(transition_fingerprint="0" * 64)
        )
        with pytest.raises(ShadowActivationTransitionRepositoryError):
            await get_p9t(session, ctx)


async def test_missing_applied_transition_row_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        row = await session.scalar(
            select(LineageRow).where(
                LineageRow.apply_id == ctx.apply_id,
                LineageRow.transition_id == ctx.transition.transition_id,
            )
        )
        await session.delete(row)
        await session.flush()
        with pytest.raises(ShadowActivationTransitionRepositoryError):
            await get_p9t(session, ctx)


async def test_governance_proof_row_tampering_fails_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        await session.execute(
            update(ProofRow)
            .where(ProofRow.apply_id == ctx.apply_id)
            .values(designated_operator_principal_id="op-someone-else")
        )
        with pytest.raises(ShadowActivationTransitionRepositoryError):
            await get_p9t(session, ctx)


async def test_ack_leaves_a_clean_close_closed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        review = await ShadowActivationTransitionRepository(
            session
        ).record_shadow_activation_transition_review(
            ctx.apply_id,
            reviewer_principal_id=REVIEWER_PRINCIPAL,
            decision=ShadowActivationTransitionReviewDecision.ACK,
            reason="reviewed and accepted",
            now=P9T_NOW,
        )
        stored = await get_p9t(session, ctx)

    assert review.review_id.startswith("SATR-")
    assert stored.evidence_status is CLOSED
    assert len(stored.reviews) == 1


async def test_dispute_overrides_ack(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        repository = ShadowActivationTransitionRepository(session)
        await repository.record_shadow_activation_transition_review(
            ctx.apply_id,
            reviewer_principal_id=REVIEWER_PRINCIPAL,
            decision=ShadowActivationTransitionReviewDecision.ACK,
            reason="looks fine",
            now=P9T_NOW,
        )
        await repository.record_shadow_activation_transition_review(
            ctx.apply_id,
            reviewer_principal_id=REVIEWER_PRINCIPAL,
            decision=ShadowActivationTransitionReviewDecision.DISPUTE,
            reason="hold shadow activation",
            now=P9T_NOW,
        )
        stored = await get_p9t(session, ctx)

    assert stored.evidence_status is DISPUTED
    assert len(stored.reviews) == 2


async def test_ack_does_not_override_blocked(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await blocked_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        repository = ShadowActivationTransitionRepository(session)
        with pytest.raises(ShadowActivationTransitionRepositoryError) as excinfo:
            await repository.record_shadow_activation_transition_review(
                ctx.apply_id,
                reviewer_principal_id=REVIEWER_PRINCIPAL,
                decision=ShadowActivationTransitionReviewDecision.DISPUTE,
                reason="cannot dispute a non-apply",
                now=P9T_NOW,
            )
        await repository.record_shadow_activation_transition_review(
            ctx.apply_id,
            reviewer_principal_id=REVIEWER_PRINCIPAL,
            decision=ShadowActivationTransitionReviewDecision.ACK,
            reason="acknowledged block",
            now=P9T_NOW,
        )
        stored = await get_p9t(session, ctx)

    assert "P9T_ACTIVATE_SHADOW_NOT_APPLIED" in str(excinfo.value)
    assert stored.evidence_status is BLOCKED


async def test_post_apply_withdraw_derives_disputed(p9t_database, tmp_path):
    """A WITHDRAW appended after the apply revokes future consumption, not the CRAT."""
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        # The SHAA journal is captured whole at record time, so the post-apply
        # WITHDRAW must already be in it -- the same convention P9O follows.
        withdraw_authorization_after_apply(ctx, now=P9T_NOW)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    assert stored.evidence_status is DISPUTED
    assert stored.authorization.revoked_after_apply is True
    assert stored.authorization.revoking_action_type == "WITHDRAW"
    assert stored.authorization.post_apply_action_count == 1
    assert stored.authorization.snapshot_prefix_length == 2
    # The applied CRAT is untouched: a dispute never reverses the P8U transition.
    assert stored.evidence.applied_transition_id == ctx.transition.transition_id
    assert stored.evidence.activate_shadow_applied is True


async def test_post_apply_readiness_dispute_derives_disputed(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        await dispute_readiness(ctx.s_ctx.r_ctx, session, now=P9T_NOW)
        stored = await get_p9t(session, ctx)

    assert stored.evidence_status is DISPUTED
    assert stored.readiness_current_status.value == (
        "SHADOW_ACTIVATION_READINESS_DISPUTED"
    )
    assert stored.evidence.activate_shadow_applied is True


async def test_authorization_snapshot_facts_are_read_derived(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    facts = stored.authorization
    assert facts.snapshot_prefix_length == 2  # INITIATE + CONFIRM
    assert facts.snapshot_action_count == 2
    assert facts.total_action_count == 2
    assert facts.post_apply_action_count == 0
    assert facts.revoked_after_apply is False
    assert facts.authorization_expired_after_apply is False


async def test_post_apply_ttl_expiry_is_informational(p9t_database, tmp_path):
    from backend.tests.p9t_fixtures import P9T_AFTER_TTL

    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx, now=P9T_AFTER_TTL)

    assert stored.authorization.authorization_expired_after_apply is True
    # Expiry after a valid apply does not invalidate the historical transition.
    assert stored.evidence_status is CLOSED


async def test_repository_never_calls_the_p8u_machine_or_appends(
    monkeypatch, p9t_database, tmp_path
):
    import backend.portfolio.factor_candidate_ranking_activation_machine as machine
    import backend.portfolio.factor_candidate_ranking_activation_manifest as manifest
    import backend.portfolio.factor_candidate_shadow_activation_authorization_manifest as shaa

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("P9T attempted to mutate a journal")

    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        monkeypatch.setattr(machine, "build_ranking_activation_transition", _forbidden)
        monkeypatch.setattr(
            manifest, "append_ranking_activation_transition", _forbidden
        )
        monkeypatch.setattr(
            shaa, "append_shadow_activation_authorization_action", _forbidden
        )
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    assert stored.evidence_status is CLOSED
    assert stored.evidence.network_calls == 0


async def test_not_found_returns_none(p9t_database):
    async with p9t_database["factory"]() as session:
        stored = await ShadowActivationTransitionRepository(
            session
        ).get_shadow_activation_transition_apply(
            "SATE-" + "0" * 24, now=P9T_NOW
        )

    assert stored is None
