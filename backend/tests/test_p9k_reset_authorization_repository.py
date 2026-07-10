from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_reset_authorization import (
    KisResetAuthorizationActionRecord as ActionRow,
    KisResetAuthorizationLineageRecord as LineageRow,
    KisResetAuthorizationRecord as AuthorizationRow,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    ResetAuthorizationPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_reset_authorization_repository import (
    ResetAuthorizationRepository,
    ResetAuthorizationRepositoryError,
)
from backend.tests.p9e_fixtures import P9E_NOW
from backend.tests.p9h_fixtures import P9H_NOW, record_action
from backend.tests.p9k_fixtures import (
    P9K_AFTER_TTL,
    P9K_NOW,
    authorized_context_p9k,
    ensure_stored_close,
    partial_context,
    pending_context,
    record_authorization,
    rejected_after_evidence_context,
    snapshot_current_journal,
    withdrawn_after_evidence_context,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_authorized(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        receipt = await record_authorization(session, item)
        assert receipt.stored is True
        assert receipt.action_row_count == 2
        assert receipt.appended_action_count == 2
        assert receipt.activation_lineage_row_count == 4
        assert receipt.evidence_action_count == 2
        stored = await ResetAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9K_NOW
        )
    assert stored is not None
    assert stored.evidence_status is Status.AUTHORIZATION_ACTIVE
    assert stored.snapshot.post_evidence_action_count == 0
    assert stored.snapshot.revoked_after_evidence is False
    assert len(stored.actions) == 2
    assert len(stored.activation_lineage) == 4


async def test_action_rows_persisted(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(ActionRow)
                .where(ActionRow.authorization_id == item.authorization_id)
                .order_by(ActionRow.sequence_index)
            )
        ).scalars().all()
    assert [row.action for row in rows] == ["APPROVE", "APPROVE"]
    assert sorted(row.operator_name for row in rows) == ["alice", "bob"]
    assert rows[0].previous_action_id is None
    assert rows[1].previous_action_id == rows[0].action_id
    assert all(row.post_evidence is False for row in rows)
    assert all(row.close_apply_id == item.evidence.close_apply_id for row in rows)


async def test_activation_lineage_rows_persisted(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.authorization_id == item.authorization_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    assert [row.action for row in rows] == [
        "ARM_DRY_RUN",
        "ACTIVATE_SHADOW",
        "REQUEST_ROLLBACK",
        "CONFIRM_ROLLBACK",
    ]
    assert rows[-1].to_state == "ROLLED_BACK"
    assert rows[-1].output_mode == "NONE"
    assert rows[-1].transition_id == item.evidence.current_activation_transition_id


async def test_expired_at_read_time(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        repository = ResetAuthorizationRepository(session)
        active = await repository.get_authorization(item.authorization_id, now=P9K_NOW)
        expired = await repository.get_authorization(
            item.authorization_id, now=P9K_AFTER_TTL
        )
    assert active.evidence_status is Status.AUTHORIZATION_ACTIVE
    assert expired.evidence_status is Status.AUTHORIZATION_EXPIRED


async def test_pending_and_partial_are_not_granted(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        pending = await pending_context(upstream, tmp_path / "pending")
        partial = await partial_context(upstream, tmp_path / "partial")
    async with p9k_database["factory"]() as session:
        await record_authorization(session, pending)
        await record_authorization(session, partial)
        repo = ResetAuthorizationRepository(session)
        stored_pending = await repo.get_authorization(pending.authorization_id, now=P9K_NOW)
        stored_partial = await repo.get_authorization(partial.authorization_id, now=P9K_NOW)
    assert stored_pending.evidence_status is Status.AUTHORIZATION_NOT_GRANTED
    assert stored_pending.snapshot.evidence_action_count == 0
    assert stored_partial.evidence_status is Status.AUTHORIZATION_NOT_GRANTED
    assert stored_partial.snapshot.evidence_action_count == 1


async def test_withdraw_after_evidence_is_revoked(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await withdrawn_after_evidence_context(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        stored = await ResetAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9K_NOW
        )
    assert item.evidence.status.value == "RESET_AUTHORIZED"
    assert stored.evidence_status is Status.AUTHORIZATION_REVOKED
    assert stored.snapshot.evidence_action_count == 2
    assert stored.snapshot.total_action_count == 3
    assert stored.snapshot.revoked_after_evidence is True
    assert stored.snapshot.revoking_action.value == "WITHDRAW"
    assert stored.snapshot.revoking_operator_name == "carol"
    assert [a.operator_action.action.value for a in stored.post_evidence_actions] == [
        "WITHDRAW"
    ]


async def test_reject_after_evidence_is_not_granted(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await rejected_after_evidence_context(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        stored = await ResetAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9K_NOW
        )
    assert stored.evidence_status is Status.AUTHORIZATION_NOT_GRANTED
    assert stored.snapshot.revoked_after_evidence is True
    assert stored.snapshot.revoking_action.value == "REJECT"


async def test_post_evidence_flag_marks_only_later_rows(
    p9b_database, p9k_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        item = await withdrawn_after_evidence_context(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(ActionRow)
                .where(ActionRow.authorization_id == item.authorization_id)
                .order_by(ActionRow.sequence_index)
            )
        ).scalars().all()
    assert [row.post_evidence for row in rows] == [False, False, True]


async def test_growing_journal_appends_rows_on_re_record(
    p9b_database, p9k_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        first = await record_authorization(session, item)
        await session.commit()
        repository = ResetAuthorizationRepository(session)
        assert (
            await repository.get_authorization(item.authorization_id, now=P9K_NOW)
        ).evidence_status is Status.AUTHORIZATION_ACTIVE

        record_action(
            item.ctx,
            "WITHDRAW",
            operator_name="carol",
            now=P9H_NOW + timedelta(hours=2),
        )
        grown = snapshot_current_journal(item.ctx, item.evidence)
        second = await record_authorization(session, grown)
        await session.commit()
        stored = await repository.get_authorization(item.authorization_id, now=P9K_NOW)

    assert first.appended_action_count == 2
    assert second.stored is False
    assert second.idempotent is False
    assert second.appended_action_count == 1
    assert stored.evidence_status is Status.AUTHORIZATION_REVOKED
    assert stored.snapshot.total_action_count == 3


async def test_idempotent_re_record_appends_nothing(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.commit()
        receipt = await record_authorization(session, item)
    assert receipt.stored is False
    assert receipt.idempotent is True
    assert receipt.appended_action_count == 0


async def test_fingerprint_conflict_fails_closed(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(AuthorizationRow)
            .where(AuthorizationRow.authorization_id == item.authorization_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ResetAuthorizationRepositoryError) as exc:
            await record_authorization(session, item)
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_action_tamper(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 1,
            )
            .values(operator_name="alice")
        )
        with pytest.raises(ResetAuthorizationRepositoryError) as exc:
            await ResetAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9K_NOW
            )
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_replay_parity_detects_chain_break(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 1,
            )
            .values(previous_action_id="RSAA-" + "0" * 24)
        )
        with pytest.raises(ResetAuthorizationRepositoryError):
            await ResetAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9K_NOW
            )


async def test_replay_parity_detects_post_evidence_flag_tamper(
    p9b_database, p9k_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 0,
            )
            .values(post_evidence=True)
        )
        with pytest.raises(ResetAuthorizationRepositoryError):
            await ResetAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9K_NOW
            )


async def test_activation_lineage_tamper_detected(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(LineageRow)
            .where(
                LineageRow.authorization_id == item.authorization_id,
                LineageRow.sequence_index == 3,
            )
            .values(output_mode="LEGACY_ONLY")
        )
        with pytest.raises(ResetAuthorizationRepositoryError):
            await ResetAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9K_NOW
            )


async def test_close_column_tamper_detected(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(AuthorizationRow)
            .where(AuthorizationRow.authorization_id == item.authorization_id)
            .values(close_apply_id="CTAE-" + "0" * 24)
        )
        with pytest.raises(ResetAuthorizationRepositoryError):
            await ResetAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9K_NOW
            )


async def test_record_rejects_disputed_p9e_close(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        item = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await ensure_stored_close(session, item)
        await submit_confirm_transition_review(
            session,
            item.evidence.close_apply_id,
            operator_name="eve",
            decision="DISPUTE",
            reason="close disputed",
            now=P9E_NOW,
        )
        stored_close = await ConfirmTransitionRepository(session).get_apply(
            item.evidence.close_apply_id
        )
        with pytest.raises(Exception) as exc:
            await ResetAuthorizationRepository(session).record_authorization(
                item.evidence,
                actions=item.actions,
                activation_lineage=item.activation_lineage,
                stored_close=stored_close,
                now=P9K_NOW,
            )
    assert "CLOSE_NOT_CLOSED" in str(exc.value)


async def test_audit_query_finds_revoked_authorization(
    p9b_database, p9k_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        revoked = await withdrawn_after_evidence_context(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, revoked)
        await session.commit()
        repository = ResetAuthorizationRepository(session)
        revoked_list = await repository.list_revoked_authorizations(now=P9K_NOW)
        by_close = await repository.list_authorizations_for_close(
            revoked.evidence.close_apply_id, now=P9K_NOW
        )
    assert [item.evidence.authorization_id for item in revoked_list] == [
        revoked.authorization_id
    ]
    assert revoked_list[0].snapshot.revoking_operator_name == "carol"
    assert revoked_list[0].snapshot.revoking_action.value == "WITHDRAW"
    assert [item.evidence.authorization_id for item in by_close] == [
        revoked.authorization_id
    ]


async def test_audit_query_skips_clean_authorization(p9b_database, p9k_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        clean = await authorized_context_p9k(upstream, tmp_path)
    async with p9k_database["factory"]() as session:
        await record_authorization(session, clean)
        await session.commit()
        revoked_list = await ResetAuthorizationRepository(
            session
        ).list_revoked_authorizations(now=P9K_NOW)
    assert revoked_list == []
