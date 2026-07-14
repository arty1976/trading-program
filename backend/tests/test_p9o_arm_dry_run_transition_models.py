from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_contracts import (
    ArmDryRunTransitionPersistenceContractError,
    assert_arm_dry_run_transition_closed,
    assert_arm_dry_run_transition_persistable,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus as Status,
    ArmDryRunTransitionReview,
    ArmDryRunTransitionReviewDecision,
    StoredArmDryRunTransitionApply,
    arm_dry_run_authorization_lineage_from_storage_payload,
    arm_dry_run_source_gate_from_storage_payload,
    arm_dry_run_transition_false_flags,
    arm_dry_run_transition_from_storage_payload,
    arm_dry_run_transition_lineage_from_storage_payload,
    arm_dry_run_transition_review_fingerprint,
    arm_dry_run_transition_storage_payload,
    authorization_revocation_after_apply,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_review_rules import (
    evaluate_arm_dry_run_transition_status,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.tests.p9o_fixtures import (
    P9O_NOW,
    applied_arm_dry_run_context,
    blocked_arm_dry_run_context,
    withdraw_authorization_after_apply,
)


pytestmark = pytest.mark.asyncio


async def test_storage_payload_round_trips_evidence_and_lineages(
    p9o_database, tmp_path
):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)

    evidence = arm_dry_run_transition_from_storage_payload(
        arm_dry_run_transition_storage_payload(ctx.evidence)
    )
    transition = arm_dry_run_transition_lineage_from_storage_payload(
        ctx.transition_lineage[-1].model_dump(mode="json")
    )
    action = arm_dry_run_authorization_lineage_from_storage_payload(
        ctx.authorization_lineage[-1].model_dump(mode="json")
    )
    gate = arm_dry_run_source_gate_from_storage_payload(
        ctx.source_gate.model_dump(mode="json")
    )

    assert evidence == ctx.evidence
    assert transition.transition_id == ctx.evidence.applied_transition_id
    assert action.action_id == ctx.authorization_lineage[-1].action_id
    assert gate.gate_id == ctx.evidence.source_gate_id


async def test_persistable_allows_only_the_arm_dry_run_true_triad(
    p9o_database, tmp_path
):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)

    assert_arm_dry_run_transition_persistable(ctx.evidence)
    assert ctx.evidence.transition_applied is True
    assert ctx.evidence.arm_dry_run_applied is True
    assert ctx.evidence.dry_run_armed is True
    flags = arm_dry_run_transition_false_flags(ctx.evidence)
    assert flags
    assert not any(flags.values())


async def test_review_id_is_content_addressed(p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
    payload = {
        "apply_id": ctx.apply_id,
        "operator_name": "alice",
        "decision": "ACK",
        "reason": "seen",
        "reviewed_at": P9O_NOW,
    }
    review = ArmDryRunTransitionReview(
        review_id="ADTR-" + arm_dry_run_transition_review_fingerprint(payload)[:24],
        **payload,
    )
    assert review.decision is ArmDryRunTransitionReviewDecision.ACK


async def test_status_priority_blocked_then_disputed_then_closed(
    p9o_database, tmp_path
):
    applied_dir = tmp_path / "applied"
    blocked_dir = tmp_path / "blocked"
    applied_dir.mkdir()
    blocked_dir.mkdir()
    async with p9o_database["factory"]() as session:
        applied = await applied_arm_dry_run_context(session, applied_dir)
        blocked = await blocked_arm_dry_run_context(session, blocked_dir)

    dispute = ArmDryRunTransitionReview(
        review_id="ADTR-"
        + arm_dry_run_transition_review_fingerprint(
            {
                "apply_id": applied.apply_id,
                "operator_name": "bob",
                "decision": "DISPUTE",
                "reason": "hold",
                "reviewed_at": P9O_NOW,
            }
        )[:24],
        apply_id=applied.apply_id,
        operator_name="bob",
        decision="DISPUTE",
        reason="hold",
        reviewed_at=P9O_NOW,
    )

    assert (
        evaluate_arm_dry_run_transition_status(
            blocked.evidence,
            [dispute],
            readiness_current_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
        )
        is Status.ARM_DRY_RUN_CLOSE_BLOCKED
    )
    assert (
        evaluate_arm_dry_run_transition_status(
            applied.evidence,
            [dispute],
            readiness_current_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
        )
        is Status.ARM_DRY_RUN_CLOSE_DISPUTED
    )
    assert (
        evaluate_arm_dry_run_transition_status(
            applied.evidence,
            [],
            readiness_current_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
        )
        is Status.ARM_DRY_RUN_TRANSITION_CLOSED
    )


async def test_authorization_revocation_is_derived_not_stored(
    p9o_database, tmp_path
):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        action = withdraw_authorization_after_apply(ctx)

    revoked, action_id, action_type = authorization_revocation_after_apply(
        ctx.evidence, ctx.authorization_lineage
    )
    assert revoked is True
    assert action_id == action.action_id
    assert action_type == "WITHDRAW"


async def test_downstream_closed_guard_rejects_disputed_status(
    p9o_database, tmp_path
):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
    stored = StoredArmDryRunTransitionApply(
        evidence=ctx.evidence,
        transition_lineage=ctx.transition_lineage,
        authorization_lineage=ctx.authorization_lineage,
        source_gate=ctx.source_gate,
        reviews=[],
        evidence_status=Status.ARM_DRY_RUN_CLOSE_DISPUTED,
        persisted_at=P9O_NOW,
        readiness_current_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE,
        authorization_action_count=len(ctx.authorization_lineage),
    )
    with pytest.raises(ArmDryRunTransitionPersistenceContractError):
        assert_arm_dry_run_transition_closed(stored)
