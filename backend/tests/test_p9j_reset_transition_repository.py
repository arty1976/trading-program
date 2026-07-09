from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_reset_transition import (
    KisResetAuthorizationLineageRecord as AuthRow,
    KisResetTransitionApplyRecord as ApplyRow,
    KisResetTransitionLineageRecord as LineageRow,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_reset_transition_persistence_models import (
    ResetTransitionPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
    ResetTransitionRepositoryError,
)
from backend.tests.p9e_fixtures import P9E_NOW
from backend.tests.p9j_fixtures import (
    P9J_NOW,
    applied_reset_context,
    blocked_reset_context,
    record_reset_apply,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_applied_reset(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        receipt = await record_reset_apply(session, item)
        assert receipt.stored is True
        assert receipt.idempotent is False
        assert receipt.transition_lineage_row_count == 5
        assert receipt.authorization_lineage_row_count == 2
        stored = await ResetTransitionRepository(session).get_apply(item.apply_id)

    assert stored.evidence_status is Status.RESET_CYCLE_CLOSED
    assert stored.evidence.transition_applied is True
    assert stored.evidence.reset_applied is True
    assert stored.evidence.rollback_executed is False
    assert len(stored.transition_lineage) == 5
    assert stored.transition_lineage[-1].action.value == "RESET"
    assert stored.transition_lineage[-1].to_state.value == "DISABLED"
    assert stored.transition_lineage[-1].output_mode.value == "NONE"


async def test_transition_lineage_rows_persisted(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == item.apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()

    assert [r.action for r in rows] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
        "CONFIRM_ROLLBACK",
        "RESET",
    ]
    assert rows[-1].to_state == "DISABLED"
    assert rows[-1].output_mode == "NONE"


async def test_authorization_lineage_rows_persisted(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        rows = (
            await session.execute(
                select(AuthRow)
                .where(AuthRow.apply_id == item.apply_id)
                .order_by(AuthRow.sequence_index)
            )
        ).scalars().all()

    assert [r.action for r in rows] == ["APPROVE", "APPROVE"]
    assert sorted(r.operator_name for r in rows) == ["alice", "bob"]
    assert rows[0].previous_action_id is None
    assert rows[1].previous_action_id == rows[0].action_id
    assert all(r.close_apply_id == item.evidence.close_apply_id for r in rows)


async def test_apply_row_carries_all_chain_ids(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        row = await session.scalar(
            select(ApplyRow).where(ApplyRow.apply_id == item.apply_id)
        )

    assert row.authorization_id.startswith("RSAE-")
    assert row.close_apply_id.startswith("CTAE-")
    assert row.confirm_authorization_id.startswith("CFAE-")
    assert row.confirm_candidate_id.startswith("CRCC-")
    assert row.rollback_apply_id.startswith("RTAE-")
    assert row.request_authorization_id.startswith("RRAE-")
    assert row.monitoring_candidate_id.startswith("DMRC-")
    assert row.summary_id.startswith("CDMS-")


async def test_record_blocked_reset_apply(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await blocked_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        stored = await ResetTransitionRepository(session).get_apply(item.apply_id)

    assert stored.evidence_status is Status.RESET_CLOSE_BLOCKED
    assert stored.evidence.transition_applied is False
    assert stored.evidence.reset_applied is False
    assert stored.evidence.applied_transition_id is None
    assert stored.transition_lineage[-1].action.value == "CONFIRM_ROLLBACK"


async def test_p9e_disputed_close_rejected_on_record(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await submit_confirm_transition_review(
            session,
            item.evidence.close_apply_id,
            operator_name="carol",
            decision="DISPUTE",
            reason="close contested after reset evidence",
            now=P9E_NOW,
        )
        await session.flush()
        item.stored_close = await ConfirmTransitionRepository(session).get_apply(
            item.evidence.close_apply_id
        )
        with pytest.raises(Exception) as exc:
            await record_reset_apply(session, item)
    assert "P9J_CLOSE_NOT_CLOSED" in str(exc.value)


async def test_idempotent_re_record(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        receipt = await ResetTransitionRepository(session).record_apply(
            item.evidence,
            transition_lineage=item.transition_lineage,
            authorization_lineage=item.authorization_lineage,
            stored_close=item.stored_close,
            now=P9J_NOW,
        )

    assert receipt.stored is False
    assert receipt.idempotent is True


async def test_fingerprint_conflict_fails_closed(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == item.apply_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ResetTransitionRepositoryError) as exc:
            await ResetTransitionRepository(session).record_apply(
                item.evidence,
                transition_lineage=item.transition_lineage,
                authorization_lineage=item.authorization_lineage,
                stored_close=item.stored_close,
                now=P9J_NOW,
            )
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_transition_lineage_tamper(
    p9j_database, tmp_path
):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        await session.execute(
            update(LineageRow)
            .where(LineageRow.apply_id == item.apply_id, LineageRow.sequence_index == 4)
            .values(output_mode="LEGACY_ONLY")
        )
        with pytest.raises(ResetTransitionRepositoryError) as exc:
            await ResetTransitionRepository(session).get_apply(item.apply_id)
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_authorization_lineage_tamper_detected(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        await session.execute(
            update(AuthRow)
            .where(AuthRow.apply_id == item.apply_id, AuthRow.sequence_index == 1)
            .values(operator_name="mallory")
        )
        with pytest.raises(ResetTransitionRepositoryError):
            await ResetTransitionRepository(session).get_apply(item.apply_id)


async def test_ack_keeps_reset_cycle_closed(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        repository = ResetTransitionRepository(session)
        await repository.record_review(
            item.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9J_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(item.apply_id)

    assert stored.evidence_status is Status.RESET_CYCLE_CLOSED
    assert len(stored.reviews) == 1


async def test_dispute_contests_reset_close(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await applied_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        repository = ResetTransitionRepository(session)
        await repository.record_review(
            item.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9J_NOW,
        )
        await repository.record_review(
            item.apply_id,
            operator_name="bob",
            decision="DISPUTE",
            reason="wrong",
            now=P9J_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(item.apply_id)

    assert stored.evidence_status is Status.RESET_CLOSE_DISPUTED
    assert stored.evidence.reset_applied is True


async def test_dispute_on_blocked_reset_rejected(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await blocked_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        with pytest.raises(ResetTransitionRepositoryError) as exc:
            await ResetTransitionRepository(session).record_review(
                item.apply_id,
                operator_name="alice",
                decision="DISPUTE",
                reason="nothing reset",
                now=P9J_NOW,
            )
    assert "RESET_NOT_APPLIED" in str(exc.value)


async def test_ack_on_blocked_reset_allowed(p9j_database, tmp_path):
    async with p9j_database["factory"]() as session:
        item = await blocked_reset_context(session, tmp_path)
        await record_reset_apply(session, item)
        repository = ResetTransitionRepository(session)
        review = await repository.record_review(
            item.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="noted refusal",
            now=P9J_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(item.apply_id)

    assert review.decision.value == "ACK"
    assert stored.evidence_status is Status.RESET_CLOSE_BLOCKED
