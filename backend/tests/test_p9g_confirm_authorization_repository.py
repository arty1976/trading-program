from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_confirm_rollback_authorization import (
    KisConfirmRollbackAuthorizationActionRecord as ActionRow,
    KisConfirmRollbackAuthorizationLineageRecord as LineageRow,
    KisConfirmRollbackAuthorizationRecord as AuthorizationRow,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_models import (
    ConfirmAuthorizationPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_confirm_authorization_repository import (
    ConfirmAuthorizationRepository,
    ConfirmAuthorizationRepositoryError,
)
from backend.tests.p9c_fixtures import P9C_NOW, record_action
from backend.tests.p9g_fixtures import (
    P9G_AFTER_TTL,
    P9G_NOW,
    _snapshot,
    authorized_context_p9g,
    pending_context,
    record_authorization,
    rejected_after_evidence_context,
    withdrawn_after_evidence_context,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_authorized(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        receipt = await record_authorization(session, item)
        assert receipt.stored is True
        assert receipt.action_row_count == 2  # two APPROVEs
        assert receipt.appended_action_count == 2
        assert receipt.activation_lineage_row_count == 3  # ARM, ACTIVATE
        assert receipt.evidence_action_count == 2
        stored = await ConfirmAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9G_NOW
        )
    assert stored is not None
    assert stored.evidence_status is Status.AUTHORIZATION_ACTIVE
    assert stored.snapshot.post_evidence_action_count == 0
    assert stored.snapshot.revoked_after_evidence is False
    assert len(stored.actions) == 2
    assert len(stored.activation_lineage) == 3


async def test_action_rows_persisted(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(ActionRow)
                .where(ActionRow.authorization_id == item.authorization_id)
                .order_by(ActionRow.sequence_index)
            )
        ).scalars().all()
    assert [r.action for r in rows] == ["APPROVE", "APPROVE"]
    assert sorted(r.operator_name for r in rows) == ["alice", "bob"]
    assert rows[0].previous_action_id is None
    assert rows[1].previous_action_id == rows[0].action_id
    assert all(r.post_evidence is False for r in rows)
    assert all(r.confirm_candidate_id == item.evidence.confirm_candidate_id for r in rows)


async def test_activation_lineage_rows_persisted(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.authorization_id == item.authorization_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    assert [r.action for r in rows] == ["ARM_DRY_RUN", "ACTIVATE_SHADOW", "REQUEST_ROLLBACK"]
    assert rows[-1].to_state == "ROLLBACK_REQUESTED"
    assert rows[-1].output_mode == "LEGACY_ONLY"
    assert rows[-1].transition_id == item.evidence.source_transition_id


async def test_expired_at_read_time(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        repository = ConfirmAuthorizationRepository(session)
        active = await repository.get_authorization(item.authorization_id, now=P9G_NOW)
        expired = await repository.get_authorization(
            item.authorization_id, now=P9G_AFTER_TTL
        )
    assert active.evidence_status is Status.AUTHORIZATION_ACTIVE
    assert expired.evidence_status is Status.AUTHORIZATION_EXPIRED


async def test_pending_authorization_is_not_granted(p9g_database, tmp_path):
    item = pending_context(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        stored = await ConfirmAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9G_NOW
        )
    assert item.evidence.status.value == "AUTHORIZATION_PENDING"
    assert stored.evidence_status is Status.AUTHORIZATION_NOT_GRANTED
    assert stored.snapshot.evidence_action_count == 1


async def test_withdraw_after_evidence_is_revoked(p9g_database, tmp_path):
    """The evidence says AUTHORIZED; the journal gained a WITHDRAW afterwards."""
    item = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        stored = await ConfirmAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9G_NOW
        )
    assert item.evidence.status.value == "CONFIRM_ROLLBACK_AUTHORIZED"
    assert stored.evidence_status is Status.AUTHORIZATION_REVOKED
    snapshot = stored.snapshot
    assert snapshot.evidence_action_count == 2
    assert snapshot.total_action_count == 3
    assert snapshot.post_evidence_action_count == 1
    assert snapshot.revoked_after_evidence is True
    assert snapshot.revoking_action.value == "WITHDRAW"
    assert snapshot.revoking_operator_name == "carol"
    assert [a.operator_action.action.value for a in stored.post_evidence_actions] == [
        "WITHDRAW"
    ]


async def test_reject_after_evidence_is_revoked(p9g_database, tmp_path):
    item = rejected_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        stored = await ConfirmAuthorizationRepository(session).get_authorization(
            item.authorization_id, now=P9G_NOW
        )
    # Never granted in the first place, so NOT_GRANTED outranks the revocation.
    assert stored.evidence_status is Status.AUTHORIZATION_NOT_GRANTED
    assert stored.snapshot.revoked_after_evidence is True
    assert stored.snapshot.revoking_action.value == "REJECT"


async def test_post_evidence_flag_marks_only_later_rows(p9g_database, tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        rows = (
            await session.execute(
                select(ActionRow)
                .where(ActionRow.authorization_id == item.authorization_id)
                .order_by(ActionRow.sequence_index)
            )
        ).scalars().all()
    assert [r.post_evidence for r in rows] == [False, False, True]


async def test_growing_journal_appends_rows_on_re_record(p9g_database, tmp_path):
    """Re-recording after a post-hoc WITHDRAW captures it rather than refusing."""
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        first = await record_authorization(session, item)
        await session.commit()
        repository = ConfirmAuthorizationRepository(session)
        assert (
            await repository.get_authorization(item.authorization_id, now=P9G_NOW)
        ).evidence_status is Status.AUTHORIZATION_ACTIVE

        record_action(
            item.ctx.authorization_journal,
            item.ctx.candidate,
            "WITHDRAW",
            operator_name="carol",
            now=P9C_NOW + timedelta(hours=2),
        )
        grown = _snapshot(item.ctx, item.evidence)
        second = await record_authorization(session, grown)
        await session.commit()
        stored = await repository.get_authorization(item.authorization_id, now=P9G_NOW)

    assert first.appended_action_count == 2
    assert second.stored is False
    assert second.idempotent is False
    assert second.appended_action_count == 1
    assert stored.evidence_status is Status.AUTHORIZATION_REVOKED
    assert stored.snapshot.total_action_count == 3


async def test_idempotent_re_record_appends_nothing(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.commit()
        receipt = await record_authorization(session, item)
    assert receipt.stored is False
    assert receipt.idempotent is True
    assert receipt.appended_action_count == 0


async def test_fingerprint_conflict_fails_closed(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(AuthorizationRow)
            .where(AuthorizationRow.authorization_id == item.authorization_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError) as exc:
            await record_authorization(session, item)
    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_action_tamper(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 1,
            )
            .values(operator_name="alice")  # would be a duplicate approver
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError) as exc:
            await ConfirmAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9G_NOW
            )
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_replay_parity_detects_chain_break(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 1,
            )
            .values(previous_action_id="CFAA-" + "0" * 24)
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError):
            await ConfirmAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9G_NOW
            )


async def test_replay_parity_detects_post_evidence_flag_tamper(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 0,
            )
            .values(post_evidence=True)
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError):
            await ConfirmAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9G_NOW
            )


async def test_activation_lineage_tamper_detected(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(LineageRow)
            .where(
                LineageRow.authorization_id == item.authorization_id,
                LineageRow.sequence_index == 1,
            )
            .values(output_mode="LEGACY_ONLY")
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError):
            await ConfirmAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9G_NOW
            )


async def test_candidate_binding_tamper_detected(p9g_database, tmp_path):
    item = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, item)
        await session.execute(
            update(AuthorizationRow)
            .where(AuthorizationRow.authorization_id == item.authorization_id)
            .values(confirm_candidate_id="CRCC-" + "0" * 24)
        )
        with pytest.raises(ConfirmAuthorizationRepositoryError):
            await ConfirmAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9G_NOW
            )


async def test_audit_query_finds_revoked_authorization(p9g_database, tmp_path):
    revoked = withdrawn_after_evidence_context(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, revoked)
        await session.commit()
        repository = ConfirmAuthorizationRepository(session)
        revoked_list = await repository.list_revoked_authorizations(now=P9G_NOW)
        by_candidate = await repository.list_authorizations_for_candidate(
            revoked.evidence.confirm_candidate_id, now=P9G_NOW
        )
    assert [r.evidence.authorization_id for r in revoked_list] == [
        revoked.authorization_id
    ]
    assert revoked_list[0].snapshot.revoking_operator_name == "carol"
    assert revoked_list[0].snapshot.revoking_action.value == "WITHDRAW"
    assert [r.evidence.authorization_id for r in by_candidate] == [
        revoked.authorization_id
    ]


async def test_audit_query_skips_clean_authorization(p9g_database, tmp_path):
    clean = authorized_context_p9g(tmp_path)
    async with p9g_database["factory"]() as session:
        await record_authorization(session, clean)
        await session.commit()
        revoked_list = await ConfirmAuthorizationRepository(
            session
        ).list_revoked_authorizations(now=P9G_NOW)
    assert revoked_list == []
