from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_arm_dry_run_transition import (
    KisArmDryRunAuthorizationLineageRecord as AuthRow,
    KisArmDryRunTransitionApplyRecord as ApplyRow,
    KisArmDryRunTransitionLineageRecord as LineageRow,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus as Status,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
    ArmDryRunTransitionRepositoryError,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationActionEvidence,
    new_rollout_start_authorization_action_fingerprint,
)
from backend.tests.p9o_fixtures import (
    P9O_NOW,
    applied_arm_dry_run_context,
    blocked_arm_dry_run_context,
    record_arm_dry_run_apply,
    withdraw_authorization_after_apply,
)


pytestmark = pytest.mark.asyncio


async def test_record_and_get_applied_arm_dry_run(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        receipt = await record_arm_dry_run_apply(session, ctx)
        stored = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )

    assert receipt.stored is True
    assert receipt.idempotent is False
    assert receipt.transition_lineage_row_count == len(ctx.transition_lineage)
    assert receipt.authorization_lineage_row_count == 2
    assert stored.evidence_status is Status.ARM_DRY_RUN_TRANSITION_CLOSED
    assert stored.evidence.transition_applied is True
    assert stored.evidence.arm_dry_run_applied is True
    assert stored.evidence.dry_run_armed is True
    assert stored.evidence.rollout_started is False
    assert stored.evidence.shadow_activated is False
    assert stored.transition_lineage[-1].action.value == "ARM_DRY_RUN"
    assert stored.transition_lineage[-1].to_state.value == "DRY_RUN_ARMED"
    assert stored.transition_lineage[-1].output_mode.value == "DRY_RUN"


async def test_transition_lineage_rows_persisted(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        rows = (
            await session.execute(
                select(LineageRow)
                .where(LineageRow.apply_id == ctx.apply_id)
                .order_by(LineageRow.sequence_index)
            )
        ).scalars().all()

    assert [r.action for r in rows][-2:] == ["RESET", "ARM_DRY_RUN"]
    assert rows[-1].previous_transition_id == ctx.evidence.source_reset_transition_id
    assert rows[-1].to_state == "DRY_RUN_ARMED"
    assert rows[-1].output_mode == "DRY_RUN"
    assert rows[-1].source_gate_id == ctx.evidence.source_gate_id


async def test_authorization_lineage_rows_persisted(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        rows = (
            await session.execute(
                select(AuthRow)
                .where(AuthRow.apply_id == ctx.apply_id)
                .order_by(AuthRow.sequence_index)
            )
        ).scalars().all()

    assert [r.action for r in rows] == ["APPROVE", "APPROVE"]
    assert sorted(r.operator_name for r in rows) == ["alice", "bob"]
    assert rows[0].previous_action_id is None
    assert rows[1].previous_action_id == rows[0].action_id
    assert all(r.readiness_id == ctx.evidence.readiness_id for r in rows)


async def test_apply_row_carries_all_chain_ids(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        row = await session.scalar(
            select(ApplyRow).where(ApplyRow.apply_id == ctx.apply_id)
        )

    assert row.authorization_id.startswith("NSAE-")
    assert row.readiness_id.startswith("NRRE-")
    assert row.reset_apply_id.startswith("RSTE-")
    assert row.reset_authorization_id.startswith("RSAE-")
    assert row.rollback_close_id.startswith("CTAE-")
    assert row.source_reset_transition_id.startswith("CRAT-")
    assert row.applied_transition_id.startswith("CRAT-")


async def test_record_blocked_arm_dry_run_apply(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await blocked_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        stored = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )

    assert stored.evidence_status is Status.ARM_DRY_RUN_CLOSE_BLOCKED
    assert stored.evidence.transition_applied is False
    assert stored.evidence.applied_transition_id is None
    assert stored.transition_lineage[-1].action.value == "RESET"


async def test_idempotent_re_record(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        receipt = await ArmDryRunTransitionRepository(session).record_apply(
            ctx.evidence,
            transition_lineage=ctx.transition_lineage,
            authorization_lineage=ctx.authorization_lineage,
            source_gate=ctx.source_gate,
            now=P9O_NOW,
        )

    assert receipt.stored is False
    assert receipt.idempotent is True


async def test_fingerprint_conflict_fails_closed(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        await session.execute(
            update(ApplyRow)
            .where(ApplyRow.apply_id == ctx.apply_id)
            .values(output_fingerprint="f" * 64)
        )
        with pytest.raises(ArmDryRunTransitionRepositoryError) as exc:
            await ArmDryRunTransitionRepository(session).record_apply(
                ctx.evidence,
                transition_lineage=ctx.transition_lineage,
                authorization_lineage=ctx.authorization_lineage,
                source_gate=ctx.source_gate,
                now=P9O_NOW,
            )

    assert "FINGERPRINT_CONFLICT" in str(exc.value)


async def test_replay_parity_detects_transition_tamper(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        await session.execute(
            update(LineageRow)
            .where(LineageRow.apply_id == ctx.apply_id, LineageRow.sequence_index == 5)
            .values(output_mode="NONE")
        )
        with pytest.raises(ArmDryRunTransitionRepositoryError) as exc:
            await ArmDryRunTransitionRepository(session).get_apply(
                ctx.apply_id, now=P9O_NOW
            )

    assert "REPLAY_MISMATCH" in str(exc.value)


async def test_authorization_lineage_tamper_detected(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        await session.execute(
            update(AuthRow)
            .where(AuthRow.apply_id == ctx.apply_id, AuthRow.sequence_index == 1)
            .values(operator_name="mallory")
        )
        with pytest.raises(ArmDryRunTransitionRepositoryError):
            await ArmDryRunTransitionRepository(session).get_apply(
                ctx.apply_id, now=P9O_NOW
            )


async def test_duplicate_approver_lineage_rejected(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        first, second = ctx.authorization_lineage
        payload = second.model_dump(mode="python")
        payload["operator_action"] = first.operator_action
        payload.pop("action_id", None)
        payload.pop("output_fingerprint", None)
        generated_at = payload.pop("generated_at")
        fingerprint = new_rollout_start_authorization_action_fingerprint(payload)
        duplicate = NewRolloutStartAuthorizationActionEvidence(
            action_id="NSAA-" + fingerprint[:24],
            output_fingerprint=fingerprint,
            generated_at=generated_at,
            **payload,
        )
        with pytest.raises(Exception) as exc:
            await ArmDryRunTransitionRepository(session).record_apply(
                ctx.evidence,
                transition_lineage=ctx.transition_lineage,
                authorization_lineage=[first, duplicate],
                source_gate=ctx.source_gate,
                now=P9O_NOW,
            )

    assert "DUPLICATE_APPROVER" in str(exc.value)


async def test_ack_keeps_arm_dry_run_closed(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        repo = ArmDryRunTransitionRepository(session)
        await repo.record_review(
            ctx.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9O_NOW,
        )
        stored = await repo.get_apply(ctx.apply_id, now=P9O_NOW)

    assert stored.evidence_status is Status.ARM_DRY_RUN_TRANSITION_CLOSED
    assert len(stored.reviews) == 1


async def test_dispute_contests_arm_dry_run_close(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        repo = ArmDryRunTransitionRepository(session)
        await repo.record_review(
            ctx.apply_id,
            operator_name="alice",
            decision="ACK",
            reason="seen",
            now=P9O_NOW,
        )
        await repo.record_review(
            ctx.apply_id,
            operator_name="bob",
            decision="DISPUTE",
            reason="wrong",
            now=P9O_NOW,
        )
        stored = await repo.get_apply(ctx.apply_id, now=P9O_NOW)

    assert stored.evidence_status is Status.ARM_DRY_RUN_CLOSE_DISPUTED


async def test_dispute_on_blocked_apply_rejected(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await blocked_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        with pytest.raises(ArmDryRunTransitionRepositoryError) as exc:
            await ArmDryRunTransitionRepository(session).record_review(
                ctx.apply_id,
                operator_name="alice",
                decision="DISPUTE",
                reason="nothing armed",
                now=P9O_NOW,
            )

    assert "ARM_DRY_RUN_NOT_APPLIED" in str(exc.value)


async def test_later_p9l_dispute_marks_p9o_disputed(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await record_arm_dry_run_apply(session, ctx)
        before = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )
        await NewRolloutReadinessRepository(session).record_review(
            ctx.evidence.readiness_id,
            operator_name="carol",
            decision=NewRolloutReadinessReviewDecision.DISPUTE,
            reason="pause dry-run audit",
            now=P9O_NOW,
            live_activation_lineage=ctx.transition_lineage[:-1],
        )
        after = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )

    assert before.evidence_status is Status.ARM_DRY_RUN_TRANSITION_CLOSED
    assert after.evidence_status is Status.ARM_DRY_RUN_CLOSE_DISPUTED


async def test_post_apply_authorization_withdraw_marks_disputed(
    p9o_database, tmp_path
):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        action = withdraw_authorization_after_apply(ctx)
        await record_arm_dry_run_apply(session, ctx)
        stored = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )

    assert stored.evidence_status is Status.ARM_DRY_RUN_CLOSE_DISPUTED
    assert stored.authorization_revoked_after_apply is True
    assert stored.revoking_action_id == action.action_id
    assert stored.revoking_action_type == "WITHDRAW"


async def test_missing_source_gate_rejected_for_applied(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        with pytest.raises(Exception) as exc:
            await ArmDryRunTransitionRepository(session).record_apply(
                ctx.evidence,
                transition_lineage=ctx.transition_lineage,
                authorization_lineage=ctx.authorization_lineage,
                source_gate=None,
                now=P9O_NOW,
            )

    assert "SOURCE_GATE_REQUIRED" in str(exc.value)


async def test_repository_does_not_append_or_call_activation_machine(
    monkeypatch, p9o_database, tmp_path
):
    import backend.portfolio.factor_candidate_ranking_activation_manifest as manifest
    import backend.portfolio.factor_candidate_ranking_activation_machine as machine

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("P9O attempted to mutate P8U")

    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        monkeypatch.setattr(manifest, "append_ranking_activation_transition", _forbidden)
        monkeypatch.setattr(machine, "build_ranking_activation_transition", _forbidden)
        before = len(ctx.transition_lineage)
        await record_arm_dry_run_apply(session, ctx)

    assert len(ctx.transition_lineage) == before
