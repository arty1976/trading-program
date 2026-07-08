from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_confirm_transition import (
    KisConfirmAuthorizationLineageRecord as AuthRow,
    KisConfirmTransitionApplyRecord as ApplyRow,
    KisConfirmTransitionLineageRecord as LineageRow,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
    ConfirmTransitionRepositoryError,
)
from backend.tests.p9e_fixtures import (
    P9E_NOW,
    blocked_context,
    closed_context,
    disputed_upstream_context,
    record_apply,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_closed(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        receipt = await record_apply(session, closed)
        assert receipt.stored is True
        assert receipt.idempotent is False
        # ARM, ACTIVATE, REQUEST_ROLLBACK, CONFIRM_ROLLBACK
        assert receipt.transition_lineage_row_count == 4
        assert receipt.authorization_lineage_row_count == 2  # two APPROVEs
        stored = await ConfirmTransitionRepository(session).get_apply(closed.apply_id)
    assert stored is not None
    assert stored.evidence_status is Status.ROLLBACK_CHAIN_CLOSED
    assert stored.evidence.transition_applied is True
    assert len(stored.transition_lineage) == 4
    assert len(stored.authorization_lineage) == 2
    assert stored.transition_lineage[-1].transition_id == closed.evidence.applied_transition_id


async def test_transition_lineage_rows_persisted(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == closed.apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    assert [r.action for r in rows] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
        "CONFIRM_ROLLBACK",
    ]
    assert rows[-1].to_state == "ROLLED_BACK"
    assert rows[-1].output_mode == "NONE"


async def test_authorization_lineage_rows_persisted(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        rows = (
            await session.execute(
                select(AuthRow)
                .where(AuthRow.apply_id == closed.apply_id)
                .order_by(AuthRow.sequence_index)
            )
        ).scalars().all()
    assert [r.action for r in rows] == ["APPROVE", "APPROVE"]
    assert sorted(r.operator_name for r in rows) == ["alice", "bob"]
    assert rows[0].previous_action_id is None
    assert rows[1].previous_action_id == rows[0].action_id
    assert all(r.confirm_candidate_id == closed.evidence.confirm_candidate_id for r in rows)


async def test_carry_through_columns_persisted(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        row = await session.scalar(
            select(ApplyRow).where(ApplyRow.apply_id == closed.apply_id)
        )
    assert row.authorization_id.startswith("CFAE-")
    assert row.confirm_candidate_id.startswith("CRCC-")
    assert row.source_apply_id.startswith("RTAE-")
    assert row.request_authorization_id.startswith("RRAE-")
    assert row.monitoring_candidate_id.startswith("DMRC-")
    assert row.summary_id.startswith("CDMS-")


async def test_record_blocked_apply(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        stored = await ConfirmTransitionRepository(session).get_apply(blocked.apply_id)
    assert stored.evidence_status is Status.CLOSE_BLOCKED
    assert stored.evidence.transition_applied is False
    assert stored.evidence.applied_transition_id is None
    # The observed chain stops at ROLLBACK_REQUESTED.
    assert len(stored.transition_lineage) == 3
    assert stored.transition_lineage[-1].to_state.value == "ROLLBACK_REQUESTED"


async def test_upstream_disputed_apply_is_close_blocked(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        disputed = await disputed_upstream_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, disputed)
        stored = await ConfirmTransitionRepository(session).get_apply(disputed.apply_id)
    assert stored.evidence_status is Status.CLOSE_BLOCKED
    assert stored.evidence.confirm_candidate_still_valid is False


async def test_idempotent_re_record(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        receipt = await ConfirmTransitionRepository(session).record_apply(
            closed.evidence,
            transition_lineage=closed.transition_lineage,
            authorization_lineage=closed.authorization_lineage,
            now=P9E_NOW,
        )
    assert receipt.stored is False
    assert receipt.idempotent is True


async def test_fingerprint_conflict_fails_closed(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == closed.apply_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ConfirmTransitionRepositoryError) as exc:
            await ConfirmTransitionRepository(session).record_apply(
                closed.evidence,
                transition_lineage=closed.transition_lineage,
                authorization_lineage=closed.authorization_lineage,
                now=P9E_NOW,
            )
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_transition_lineage_tamper(
    p9b_database, p9e_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.execute(
            update(LineageRow)
            .where(LineageRow.apply_id == closed.apply_id, LineageRow.sequence_index == 3)
            .values(output_mode="LEGACY_ONLY")
        )
        with pytest.raises(ConfirmTransitionRepositoryError) as exc:
            await ConfirmTransitionRepository(session).get_apply(closed.apply_id)
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_replay_parity_detects_chain_break(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.execute(
            update(LineageRow)
            .where(LineageRow.apply_id == closed.apply_id, LineageRow.sequence_index == 2)
            .values(previous_transition_id="CRAT-" + "0" * 24)
        )
        with pytest.raises(ConfirmTransitionRepositoryError):
            await ConfirmTransitionRepository(session).get_apply(closed.apply_id)


async def test_authorization_lineage_tamper_detected(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.execute(
            update(AuthRow)
            .where(AuthRow.apply_id == closed.apply_id, AuthRow.sequence_index == 1)
            .values(operator_name="mallory")
        )
        with pytest.raises(ConfirmTransitionRepositoryError):
            await ConfirmTransitionRepository(session).get_apply(closed.apply_id)


async def test_carry_through_tamper_detected(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == closed.apply_id)
            .values(monitoring_candidate_id="DMRC-" + "0" * 24)
        )
        with pytest.raises(ConfirmTransitionRepositoryError):
            await ConfirmTransitionRepository(session).get_apply(closed.apply_id)


async def test_ack_keeps_the_chain_closed(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        repository = ConfirmTransitionRepository(session)
        await repository.record_review(
            closed.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9E_NOW
        )
        await session.commit()
        stored = await repository.get_apply(closed.apply_id)
    assert stored.evidence_status is Status.ROLLBACK_CHAIN_CLOSED
    assert len(stored.reviews) == 1


async def test_dispute_contests_the_close(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        repository = ConfirmTransitionRepository(session)
        await repository.record_review(
            closed.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9E_NOW
        )
        await session.commit()
        await repository.record_review(
            closed.apply_id, operator_name="bob", decision="DISPUTE", reason="wrong", now=P9E_NOW
        )
        await session.commit()
        stored = await repository.get_apply(closed.apply_id)
    # DISPUTE outranks ACK, but the P8U journal still reads ROLLED_BACK.
    assert stored.evidence_status is Status.CLOSE_DISPUTED
    assert stored.evidence.transition_applied is True


async def test_dispute_on_blocked_apply_rejected(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        with pytest.raises(ConfirmTransitionRepositoryError) as exc:
            await ConfirmTransitionRepository(session).record_review(
                blocked.apply_id,
                operator_name="alice",
                decision="DISPUTE",
                reason="nothing closed",
                now=P9E_NOW,
            )
    assert "NOT_APPLIED" in str(exc.value)


async def test_ack_on_blocked_apply_allowed(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        blocked = await blocked_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, blocked)
        repository = ConfirmTransitionRepository(session)
        review = await repository.record_review(
            blocked.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="noted the refusal",
            now=P9E_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(blocked.apply_id)
    assert review.decision.value == "ACK"
    assert stored.evidence_status is Status.CLOSE_BLOCKED


async def test_review_is_idempotent(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        repository = ConfirmTransitionRepository(session)
        first = await repository.record_review(
            closed.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9E_NOW
        )
        await session.commit()
        second = await repository.record_review(
            closed.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9E_NOW
        )
        reviews = await repository.list_reviews(closed.apply_id)
    assert first.review_id == second.review_id
    assert len(reviews) == 1


async def test_review_on_missing_apply_fails(p9e_database):
    async with p9e_database["factory"]() as session:
        with pytest.raises(ConfirmTransitionRepositoryError) as exc:
            await ConfirmTransitionRepository(session).record_review(
                "CTAE-" + "0" * 24,
                operator_name="alice",
                decision="ACK",
                reason="seen",
                now=P9E_NOW,
            )
    assert "NOT_FOUND" in str(exc.value)


async def test_list_applies_walks_back_to_the_summary(p9b_database, p9e_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        closed = await closed_context(upstream, tmp_path)
    async with p9e_database["factory"]() as session:
        await record_apply(session, closed)
        await session.commit()
        repository = ConfirmTransitionRepository(session)
        by_auth = await repository.list_applies_for_authorization(
            closed.evidence.authorization_id
        )
        by_summary = await repository.list_applies_for_summary(closed.evidence.summary_id)
    assert [i.evidence.apply_id for i in by_auth] == [closed.apply_id]
    assert [i.evidence.apply_id for i in by_summary] == [closed.apply_id]
