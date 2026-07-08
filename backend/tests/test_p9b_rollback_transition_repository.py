from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_rollback_transition import (
    KisRollbackConfirmCandidateRecord as ConfirmRow,
    KisRollbackTransitionApplyRecord as ApplyRow,
    KisRollbackTransitionLineageRecord as LineageRow,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    RollbackTransitionApplyMode,
    RollbackTransitionPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_rollback_transition_repository import (
    RollbackTransitionRepository,
    RollbackTransitionRepositoryError,
)
from backend.tests.p9b_fixtures import (
    P9B_NOW,
    applied_context,
    blocked_context,
    preflight_evidence,
    record_apply,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_applied(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        receipt = await record_apply(session, applied)
        assert receipt.stored is True
        assert receipt.idempotent is False
        assert receipt.lineage_row_count == 3  # ARM, ACTIVATE, REQUEST_ROLLBACK
        stored = await RollbackTransitionRepository(session).get_apply(applied.apply_id)
    assert stored is not None
    assert stored.evidence_status is Status.APPLIED_UNREVIEWED
    assert stored.apply_mode is RollbackTransitionApplyMode.APPLY
    assert stored.evidence.transition_applied is True
    assert len(stored.lineage) == 3
    assert stored.lineage[-1].transition_id == applied.evidence.applied_transition_id


async def test_lineage_rows_persisted(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == applied.apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    assert [r.sequence_index for r in rows] == [0, 1, 2]
    assert [r.action for r in rows] == ["ARM_DRY_RUN", "ACTIVATE_SHADOW", "REQUEST_ROLLBACK"]
    assert rows[-1].to_state == "ROLLBACK_REQUESTED"
    assert rows[-1].output_mode == "LEGACY_ONLY"


async def test_record_blocked_apply(p9b_database, tmp_path):
    blocked = blocked_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, blocked)
        stored = await RollbackTransitionRepository(session).get_apply(blocked.apply_id)
    assert stored.evidence_status is Status.APPLY_BLOCKED
    assert stored.evidence.transition_applied is False
    assert stored.evidence.applied_transition_id is None
    # The observed chain is still persisted for audit.
    assert len(stored.lineage) == 2
    assert stored.lineage[-1].to_state.value == "SHADOW_ACTIVE"


async def test_idempotent_re_record(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        receipt = await RollbackTransitionRepository(session).record_apply(
            applied.evidence, lineage=applied.lineage, now=P9B_NOW
        )
    assert receipt.stored is False
    assert receipt.idempotent is True


async def test_fingerprint_conflict_fails_closed(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == applied.apply_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(RollbackTransitionRepositoryError) as exc:
            await RollbackTransitionRepository(session).record_apply(
                applied.evidence, lineage=applied.lineage, now=P9B_NOW
            )
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_preflight_mode_cannot_claim_apply(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        with pytest.raises(RollbackTransitionRepositoryError) as exc:
            await RollbackTransitionRepository(session).record_apply(
                applied.evidence,
                lineage=applied.lineage,
                apply_mode=RollbackTransitionApplyMode.PREFLIGHT,
                now=P9B_NOW,
            )
    assert "PREFLIGHT_CANNOT_APPLY" in str(exc.value)


async def test_replay_parity_detects_lineage_tamper(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.execute(
            update(LineageRow)
            .where(
                LineageRow.apply_id == applied.apply_id,
                LineageRow.sequence_index == 2,
            )
            .values(to_state="ROLLED_BACK")
        )
        with pytest.raises(RollbackTransitionRepositoryError) as exc:
            await RollbackTransitionRepository(session).get_apply(applied.apply_id)
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_replay_parity_detects_chain_break(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.execute(
            update(LineageRow)
            .where(
                LineageRow.apply_id == applied.apply_id,
                LineageRow.sequence_index == 1,
            )
            .values(previous_transition_id="CRAT-" + "0" * 24)
        )
        with pytest.raises(RollbackTransitionRepositoryError):
            await RollbackTransitionRepository(session).get_apply(applied.apply_id)


async def test_binding_tamper_detected(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == applied.apply_id)
            .values(authorization_id="RRAE-" + "0" * 24)
        )
        with pytest.raises(RollbackTransitionRepositoryError):
            await RollbackTransitionRepository(session).get_apply(applied.apply_id)


async def test_confirm_review_creates_candidate(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        repository = RollbackTransitionRepository(session)
        await repository.record_review(
            applied.apply_id,
            operator_name="alice",
            decision="CONFIRM",
            reason="rollback request looks right",
            now=P9B_NOW,
        )
        await session.commit()
        rows = (
            await session.execute(
                select(ConfirmRow).where(ConfirmRow.apply_id == applied.apply_id)
            )
        ).scalars().all()
        stored = await repository.get_apply(applied.apply_id)
    assert len(rows) == 1
    assert rows[0].proposed_action == "CONFIRM_ROLLBACK"
    assert rows[0].from_state == "ROLLBACK_REQUESTED"
    assert rows[0].to_state == "ROLLED_BACK"
    assert rows[0].executed is False
    assert rows[0].rollback_execution_allowed is False
    assert stored.evidence_status is Status.CONFIRM_ROLLBACK_CANDIDATE
    candidate = stored.confirm_candidates[0]
    assert candidate.source_transition_id == applied.evidence.applied_transition_id


async def test_dispute_before_confirm_suppresses_candidate(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        repository = RollbackTransitionRepository(session)
        await repository.record_review(
            applied.apply_id,
            operator_name="bob",
            decision="DISPUTE",
            reason="should not have applied",
            now=P9B_NOW,
        )
        await session.commit()
        await repository.record_review(
            applied.apply_id,
            operator_name="alice",
            decision="CONFIRM",
            reason="looks fine",
            now=P9B_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(applied.apply_id)
    assert stored.evidence_status is Status.APPLIED_DISPUTED
    assert stored.confirm_candidates == []


async def test_ack_only_is_acknowledged(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        repository = RollbackTransitionRepository(session)
        await repository.record_review(
            applied.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9B_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(applied.apply_id)
    assert stored.evidence_status is Status.APPLIED_ACKNOWLEDGED
    assert stored.confirm_candidates == []


async def test_confirm_on_blocked_apply_rejected(p9b_database, tmp_path):
    blocked = blocked_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, blocked)
        repository = RollbackTransitionRepository(session)
        with pytest.raises(RollbackTransitionRepositoryError) as exc:
            await repository.record_review(
                blocked.apply_id,
                operator_name="alice",
                decision="CONFIRM",
                reason="nothing applied",
                now=P9B_NOW,
            )
    assert "NOT_APPLIED" in str(exc.value)


async def test_ack_on_blocked_apply_allowed(p9b_database, tmp_path):
    blocked = blocked_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, blocked)
        repository = RollbackTransitionRepository(session)
        review = await repository.record_review(
            blocked.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="noted the refusal",
            now=P9B_NOW,
        )
        await session.commit()
        stored = await repository.get_apply(blocked.apply_id)
    assert review.decision.value == "ACK"
    # A blocked apply stays blocked regardless of reviews.
    assert stored.evidence_status is Status.APPLY_BLOCKED


async def test_review_is_idempotent(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        repository = RollbackTransitionRepository(session)
        first = await repository.record_review(
            applied.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9B_NOW
        )
        await session.commit()
        second = await repository.record_review(
            applied.apply_id, operator_name="alice", decision="ACK", reason="seen", now=P9B_NOW
        )
        reviews = await repository.list_reviews(applied.apply_id)
    assert first.review_id == second.review_id
    assert len(reviews) == 1


async def test_review_on_missing_apply_fails(p9b_database):
    async with p9b_database["factory"]() as session:
        with pytest.raises(RollbackTransitionRepositoryError) as exc:
            await RollbackTransitionRepository(session).record_review(
                "RTAE-" + "0" * 24,
                operator_name="alice",
                decision="ACK",
                reason="seen",
                now=P9B_NOW,
            )
    assert "NOT_FOUND" in str(exc.value)


async def test_preflight_record_and_read(p9b_database, tmp_path):
    evidence = preflight_evidence(tmp_path)
    async with p9b_database["factory"]() as session:
        repository = RollbackTransitionRepository(session)
        receipt = await repository.record_preflight(evidence, now=P9B_NOW)
        await session.commit()
        again = await repository.record_preflight(evidence, now=P9B_NOW)
        loaded = await repository.get_preflight(evidence.preflight_id)
    assert receipt.stored is True
    assert receipt.outcome.value == "PREFLIGHT_PASSED"
    assert again.idempotent is True
    assert loaded.preflight_id == evidence.preflight_id
    assert loaded.transition_applied is False


async def test_blocked_preflight_recorded(p9b_database, tmp_path):
    evidence = preflight_evidence(tmp_path, operator="mallory")
    async with p9b_database["factory"]() as session:
        repository = RollbackTransitionRepository(session)
        receipt = await repository.record_preflight(evidence, now=P9B_NOW)
        await session.commit()
        loaded = await repository.get_preflight(evidence.preflight_id)
    assert receipt.outcome.value == "PREFLIGHT_BLOCKED"
    assert loaded.applier_is_approver is False


async def test_list_applies_for_authorization(p9b_database, tmp_path):
    applied = applied_context(tmp_path)
    async with p9b_database["factory"]() as session:
        await record_apply(session, applied)
        await session.commit()
        stored = await RollbackTransitionRepository(session).list_applies_for_authorization(
            applied.evidence.authorization_id
        )
    assert [item.evidence.apply_id for item in stored] == [applied.apply_id]
