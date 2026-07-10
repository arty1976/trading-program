from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_new_rollout_cycle_readiness import (
    KisNewRolloutCycleReadinessLineageRecord as LineageRow,
    KisNewRolloutCycleReadinessRecord as ReadinessRow,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus as Status,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
    NewRolloutReadinessRepositoryError,
)
from backend.tests.p9e_fixtures import P9E_NOW
from backend.tests.p9l_fixtures import (
    P9L_AFTER_TTL,
    P9L_NOW,
    blocked_readiness_context,
    readiness_context,
    record_readiness,
    withdraw_authorization_after_evidence,
)


pytestmark = pytest.mark.asyncio


async def test_clean_cycle_is_ready_candidate(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        receipt, evidence = await record_readiness(session, ctx)
        assert receipt.stored is True
        stored = await NewRolloutReadinessRepository(session).get_readiness(
            evidence.readiness_id, now=P9L_NOW, live_activation_lineage=ctx.live_activation_lineage()
        )
    assert evidence.readiness_status is Status.NEW_ROLLOUT_READY_CANDIDATE
    assert stored.evidence_status is Status.NEW_ROLLOUT_READY_CANDIDATE
    assert stored.evidence.new_rollout_ready_candidate is True
    assert stored.evidence.observed_activation_state.value == "DISABLED"
    assert stored.evidence.observed_output_mode.value == "NONE"
    assert stored.evidence.reset_transition_id is not None
    assert len(stored.lineage) == 12


async def test_ready_candidate_lineage_rows(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.readiness_id == evidence.readiness_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    types = [row.lineage_type for row in rows]
    assert types[0] == "P9J_RESET_CLOSE"
    assert types[-1] == "P8U_RESET_TRANSITION"
    assert rows[-1].lineage_id == evidence.reset_transition_id


async def test_blocked_p9j_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await blocked_readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        stored = await NewRolloutReadinessRepository(session).get_readiness(
            evidence.readiness_id, now=P9L_NOW
        )
    assert evidence.readiness_status is Status.NEW_ROLLOUT_READINESS_BLOCKED
    assert stored.evidence_status is Status.NEW_ROLLOUT_READINESS_BLOCKED
    assert stored.evidence.new_rollout_ready_candidate is False
    assert stored.evidence.reset_transition_id is None


async def test_later_p9e_dispute_detected_on_fresh_read(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        await session.commit()
        repo = NewRolloutReadinessRepository(session)
        before = await repo.get_readiness(evidence.readiness_id, now=P9L_NOW)
        await submit_confirm_transition_review(
            session,
            evidence.rollback_close_id,
            operator_name="carol",
            decision="DISPUTE",
            reason="the rollback close was wrong",
            now=P9E_NOW,
        )
        after = await repo.get_readiness(evidence.readiness_id, now=P9L_NOW)
    assert before.evidence_status is Status.NEW_ROLLOUT_READY_CANDIDATE
    assert after.evidence_status is Status.NEW_ROLLOUT_READINESS_DISPUTED
    # The original recorded row is not mutated.
    assert after.evidence.readiness_status is Status.NEW_ROLLOUT_READY_CANDIDATE


async def test_post_evidence_authorization_withdraw_disputes(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
        withdraw_authorization_after_evidence(ctx)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        stored = await NewRolloutReadinessRepository(session).get_readiness(
            evidence.readiness_id, now=P9L_NOW
        )
    assert stored.evidence_status is Status.NEW_ROLLOUT_READINESS_DISPUTED
    assert stored.evidence.authorization_revoked_after_evidence is True
    assert stored.evidence.revoking_action_type == "WITHDRAW"


async def test_authorization_expiry_after_apply_does_not_block(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        await session.commit()
        repo = NewRolloutReadinessRepository(session)
        expired = await repo.get_readiness(
            evidence.readiness_id,
            now=P9L_AFTER_TTL,
            live_activation_lineage=ctx.live_activation_lineage(),
        )
    assert expired.evidence_status is Status.NEW_ROLLOUT_READY_CANDIDATE
    assert expired.evidence.authorization_valid_at_apply is True


async def test_p8u_state_drift_blocks(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    drifted = ctx.live_activation_lineage()[:-1]  # drop the RESET head -> confirm head
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx, live_lineage=drifted)
    assert evidence.readiness_status is Status.NEW_ROLLOUT_READINESS_BLOCKED
    assert evidence.observed_activation_state.value == "ROLLED_BACK"


async def test_idempotent_re_record(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        first, evidence = await record_readiness(session, ctx)
        await session.commit()
        repo = NewRolloutReadinessRepository(session)
        stored_reset = None  # re-record identical evidence + lineage
        from backend.tests.p9l_fixtures import build_readiness_evidence

        again_evidence, again_lineage = await _rebuild(session, ctx)
        receipt = await repo.record_readiness(
            again_evidence, lineage=again_lineage, now=P9L_NOW
        )
    assert first.stored is True
    assert receipt.stored is False
    assert receipt.idempotent is True
    assert again_evidence.readiness_id == evidence.readiness_id


async def _rebuild(session, ctx):
    from backend.portfolio.factor_candidate_confirm_transition_repository import (
        ConfirmTransitionRepository,
    )
    from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
        build_new_rollout_readiness_evidence,
        build_new_rollout_readiness_lineage,
    )
    from backend.portfolio.factor_candidate_reset_authorization_repository import (
        ResetAuthorizationRepository,
    )
    from backend.portfolio.factor_candidate_reset_transition_repository import (
        ResetTransitionRepository,
    )

    stored_reset = await ResetTransitionRepository(session).get_apply(ctx.rste.apply_id)
    stored_close = await ConfirmTransitionRepository(session).get_apply(
        ctx.rste.close_apply_id
    )
    stored_authorization = await ResetAuthorizationRepository(session).get_authorization(
        ctx.rsae.authorization_id, now=P9L_NOW
    )
    evidence, confirm_txn, reset_txn = build_new_rollout_readiness_evidence(
        stored_reset,
        stored_authorization,
        stored_close,
        ctx.live_activation_lineage(),
        evaluated_at=P9L_NOW,
        generated_at=P9L_NOW,
    )
    lineage = build_new_rollout_readiness_lineage(evidence, confirm_txn, reset_txn)
    return evidence, lineage


async def test_fingerprint_conflict_fails_closed(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        await session.execute(
            update(ReadinessRow)
            .where(ReadinessRow.readiness_id == evidence.readiness_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(NewRolloutReadinessRepositoryError):
            await NewRolloutReadinessRepository(session).get_readiness(
                evidence.readiness_id, now=P9L_NOW
            )


async def test_column_tamper_detected(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
        await session.execute(
            update(ReadinessRow)
            .where(ReadinessRow.readiness_id == evidence.readiness_id)
            .values(confirm_candidate_id="CRCC-" + "0" * 24)
        )
        with pytest.raises(NewRolloutReadinessRepositoryError):
            await NewRolloutReadinessRepository(session).get_readiness(
                evidence.readiness_id, now=P9L_NOW
            )
