from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NEW_ROLLOUT_FALSE_FLAG_KEYS,
    NewRolloutCycleReadinessEvidence,
    NewRolloutReadinessStatus,
    new_rollout_readiness_fingerprint,
)
from backend.tests.p9l_fixtures import P9L_NOW, readiness_context, record_readiness


pytestmark = pytest.mark.asyncio


async def test_ready_evidence_pins_all_safety_flags(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
    assert evidence.readiness_status is NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE
    assert evidence.network_calls == 0
    for key in NEW_ROLLOUT_FALSE_FLAG_KEYS:
        assert getattr(evidence, key) is False


async def test_fingerprint_is_deterministic(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
    assert new_rollout_readiness_fingerprint(evidence) == evidence.output_fingerprint
    assert evidence.readiness_id == "NRRE-" + evidence.output_fingerprint[:24]


async def test_ready_evidence_roundtrips(p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        ctx = await readiness_context(upstream, tmp_path)
    async with p9l_database["factory"]() as session:
        _, evidence = await record_readiness(session, ctx)
    again = NewRolloutCycleReadinessEvidence.model_validate(
        evidence.model_dump(mode="json")
    )
    assert again == evidence


async def test_blocked_evidence_cannot_be_ready_candidate():
    with pytest.raises(ValueError):
        NewRolloutCycleReadinessEvidence(
            readiness_id="NRRE-" + "0" * 24,
            readiness_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED,
            evaluated_at=P9L_NOW,
            reset_apply_id="RSTE-" + "0" * 24,
            reset_authorization_id="RSAE-" + "0" * 24,
            rollback_close_id="CTAE-" + "0" * 24,
            confirm_authorization_id="CFAE-" + "0" * 24,
            confirm_candidate_id="CRCC-" + "0" * 24,
            rollback_apply_id="RTAE-" + "0" * 24,
            request_authorization_id="RRAE-" + "0" * 24,
            monitoring_candidate_id="DMRC-" + "0" * 24,
            summary_id="CDMS-" + "0" * 24,
            reset_transition_id="CRAT-" + "0" * 24,
            confirm_transition_id="CRAT-" + "1" * 24,
            source_transition_id="CRAT-" + "2" * 24,
            adoption_id="FSA-" + "0" * 24,
            observed_activation_state="DISABLED",
            observed_output_mode="NONE",
            reset_cycle_status="RESET_CYCLE_CLOSED",
            rollback_chain_close_status="ROLLBACK_CHAIN_CLOSED",
            authorization_snapshot_verified=True,
            authorization_valid_at_apply=True,
            authorization_currently_expired=False,
            authorization_revoked_after_evidence=False,
            activation_binding_verified=True,
            reset_replay_verified=True,
            rollback_close_replay_verified=True,
            # Contradiction: a blocked status claiming to be a ready candidate.
            new_rollout_ready_candidate=True,
            readiness_reason_codes=["P9L_TEST"],
            missing_inputs=[],
            generated_at=P9L_NOW,
            output_fingerprint="0" * 64,
        )


async def test_unsafe_flag_rejected():
    with pytest.raises(ValueError):
        NewRolloutCycleReadinessEvidence(
            readiness_id="NRRE-" + "0" * 24,
            readiness_status=NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED,
            evaluated_at=P9L_NOW,
            reset_apply_id="RSTE-" + "0" * 24,
            reset_authorization_id="RSAE-" + "0" * 24,
            rollback_close_id="CTAE-" + "0" * 24,
            confirm_authorization_id="CFAE-" + "0" * 24,
            confirm_candidate_id="CRCC-" + "0" * 24,
            rollback_apply_id="RTAE-" + "0" * 24,
            request_authorization_id="RRAE-" + "0" * 24,
            monitoring_candidate_id="DMRC-" + "0" * 24,
            summary_id="CDMS-" + "0" * 24,
            confirm_transition_id="CRAT-" + "1" * 24,
            source_transition_id="CRAT-" + "2" * 24,
            adoption_id="FSA-" + "0" * 24,
            observed_activation_state="ROLLED_BACK",
            observed_output_mode="NONE",
            reset_cycle_status="RESET_CLOSE_BLOCKED",
            rollback_chain_close_status="ROLLBACK_CHAIN_CLOSED",
            authorization_snapshot_verified=True,
            authorization_valid_at_apply=False,
            authorization_currently_expired=False,
            authorization_revoked_after_evidence=False,
            activation_binding_verified=True,
            reset_replay_verified=True,
            rollback_close_replay_verified=True,
            new_rollout_ready_candidate=False,
            readiness_reason_codes=["P9L_TEST"],
            missing_inputs=[],
            network_calls=1,  # forbidden
            generated_at=P9L_NOW,
            output_fingerprint="0" * 64,
        )
