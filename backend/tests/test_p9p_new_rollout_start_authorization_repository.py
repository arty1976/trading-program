from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_new_rollout_start_authorization import (
    KisNewRolloutStartAuthorizationActionRecord as ActionRow,
    KisNewRolloutStartAuthorizationActivationLineageRecord as LineageRow,
    KisNewRolloutStartAuthorizationRecord as AuthorizationRow,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
    NewRolloutStartAuthorizationRepositoryError,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    read_new_rollout_start_authorization_journal,
)
from backend.tests.p9m_fixtures import record_action
from backend.tests.p9p_fixtures import (
    P9P_AFTER_TTL,
    P9P_NOW,
    authorized_context_p9p,
    blocked_context_p9p,
    consumed_context_p9p,
    partial_context_p9p,
    pending_context_p9p,
    record_authorization_p9p,
    withdrawn_after_evidence_context_p9p,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_authorized(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        receipt = await record_authorization_p9p(session, item)
        stored = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(item.authorization_id, now=P9P_NOW)
    assert receipt.stored is True
    assert receipt.action_row_count == 2
    assert receipt.appended_action_count == 2
    assert receipt.snapshot_prefix_length == 2
    assert receipt.activation_lineage_row_count >= 2
    assert stored.evidence_status.value == "AUTHORIZATION_ACTIVE"
    assert stored.snapshot.revoked_after_evidence is False
    assert stored.snapshot.post_evidence_action_count == 0
    assert len(stored.actions) == 2
    assert stored.consumption.consumed_by_arm_dry_run_apply is False


async def test_action_rows_persisted(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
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
    assert all(row.readiness_id == item.evidence.readiness_id for row in rows)
    assert all(row.post_evidence is False for row in rows)


async def test_activation_lineage_rows_are_authorization_time_only(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.authorization_id == item.authorization_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()
    assert rows[-1].action == "RESET"
    assert rows[-1].to_state == "DISABLED"
    assert rows[-1].output_mode == "NONE"
    assert rows[-1].transition_id == item.evidence.reset_transition_id
    assert rows[-1].action != "ARM_DRY_RUN"


async def test_pending_partial_blocked_persist_as_not_granted(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        pending = await pending_context_p9p(session, tmp_path / "pending")
        partial = await partial_context_p9p(session, tmp_path / "partial")
        blocked = await blocked_context_p9p(session, tmp_path / "blocked")
        await record_authorization_p9p(session, pending)
        await record_authorization_p9p(session, partial)
        await record_authorization_p9p(session, blocked)
        repo = NewRolloutStartAuthorizationRepository(session)
        stored_pending = await repo.get_authorization(pending.authorization_id, now=P9P_NOW)
        stored_partial = await repo.get_authorization(partial.authorization_id, now=P9P_NOW)
        stored_blocked = await repo.get_authorization(blocked.authorization_id, now=P9P_NOW)
    assert stored_pending.evidence_status.value == "AUTHORIZATION_NOT_GRANTED"
    assert stored_pending.snapshot.snapshot_prefix_length == 0
    assert stored_partial.evidence_status.value == "AUTHORIZATION_NOT_GRANTED"
    assert stored_partial.snapshot.snapshot_prefix_length == 1
    assert stored_blocked.evidence_status.value == "AUTHORIZATION_NOT_GRANTED"


async def test_expired_at_read_time(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        repo = NewRolloutStartAuthorizationRepository(session)
        active = await repo.get_authorization(item.authorization_id, now=P9P_NOW)
        expired = await repo.get_authorization(item.authorization_id, now=P9P_AFTER_TTL)
    assert active.evidence_status.value == "AUTHORIZATION_ACTIVE"
    assert expired.evidence_status.value == "AUTHORIZATION_EXPIRED"


async def test_withdraw_after_evidence_is_revoked(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await withdrawn_after_evidence_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        stored = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(item.authorization_id, now=P9P_NOW)
    assert item.evidence.status.value == "NEW_ROLLOUT_START_AUTHORIZED"
    assert stored.evidence_status.value == "AUTHORIZATION_REVOKED"
    assert stored.snapshot.snapshot_prefix_length == 2
    assert stored.snapshot.total_action_count == 3
    assert stored.snapshot.revoking_action_type.value == "WITHDRAW"
    assert stored.snapshot.revoking_operator_name == "carol"


async def test_growing_journal_appends_rows_on_re_record(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        first = await record_authorization_p9p(session, item)
        await session.commit()
        record_action(
            item.start_ctx,
            "WITHDRAW",
            operator_name="carol",
            now=item.evidence.evaluated_at + timedelta(minutes=10),
        )
        grown = item.__class__(
            start_ctx=item.start_ctx,
            evidence=item.evidence,
            actions=read_new_rollout_start_authorization_journal(
                item.authorization_journal
            ),
            activation_lineage=item.activation_lineage,
        )
        second = await record_authorization_p9p(session, grown)
        await session.commit()
        stored = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(item.authorization_id, now=P9P_NOW)
    assert first.appended_action_count == 2
    assert second.stored is False
    assert second.appended_action_count == 1
    assert stored.evidence_status.value == "AUTHORIZATION_REVOKED"


async def test_idempotent_re_record_appends_nothing(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        await session.commit()
        receipt = await record_authorization_p9p(session, item)
    assert receipt.stored is False
    assert receipt.idempotent is True
    assert receipt.appended_action_count == 0


async def test_replay_parity_detects_action_tamper(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        await session.execute(
            update(ActionRow)
            .where(
                ActionRow.authorization_id == item.authorization_id,
                ActionRow.sequence_index == 1,
            )
            .values(operator_name="alice")
        )
        with pytest.raises(NewRolloutStartAuthorizationRepositoryError) as exc:
            await NewRolloutStartAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9P_NOW
            )
    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_column_tamper_detected(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await authorized_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        await session.execute(
            update(AuthorizationRow)
            .where(AuthorizationRow.authorization_id == item.authorization_id)
            .values(readiness_id="NRRE-" + "0" * 24)
        )
        with pytest.raises(NewRolloutStartAuthorizationRepositoryError):
            await NewRolloutStartAuthorizationRepository(session).get_authorization(
                item.authorization_id, now=P9P_NOW
            )


async def test_consumed_clean_p9o_apply_is_audit_valid(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await consumed_context_p9p(session, tmp_path)
        await record_authorization_p9p(session, item)
        stored = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(item.authorization_id, now=P9P_NOW)
    assert stored.consumption.consumed_by_arm_dry_run_apply is True
    assert stored.consumption.authorization_valid_at_apply is True
    assert stored.consumption.consumed_apply_id == item.consumed_apply.evidence.apply_id
    assert stored.consumption.consumed_transition_id == (
        item.consumed_apply.evidence.applied_transition_id
    )
    assert stored.evidence_status.value == "AUTHORIZATION_ACTIVE"


async def test_withdraw_after_p9o_apply_is_detected_but_crat_remains(p9p_database, tmp_path):
    async with p9p_database["factory"]() as session:
        item = await consumed_context_p9p(
            session, tmp_path, withdraw_after_apply=True
        )
        await record_authorization_p9p(session, item)
        stored = await NewRolloutStartAuthorizationRepository(
            session
        ).get_authorization(item.authorization_id, now=P9P_NOW)
    assert stored.consumption.consumed_by_arm_dry_run_apply is True
    assert stored.consumption.authorization_valid_at_apply is True
    assert stored.consumption.authorization_revoked_after_apply is True
    assert stored.snapshot.revoked_after_evidence is True
    assert stored.consumption.consumed_transition_id is not None
