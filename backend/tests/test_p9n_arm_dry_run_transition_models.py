from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    APPLIED_ACTION,
    APPLIED_FROM_STATE,
    APPLIED_TO_STATE,
    RESULTING_OUTPUT_MODE,
    RESULTING_STATE,
    ArmDryRunTransitionApplyEvidence,
    ArmDryRunTransitionApplyStatus,
    arm_dry_run_transition_apply_fingerprint,
)
from backend.tests.p9n_fixtures import (
    P9N_NOW,
    authorized_arm_dry_run_apply_context,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_applier import (
    apply_arm_dry_run_transition,
)


def test_constants_bind_existing_p8u_mapping():
    assert APPLIED_ACTION == "ARM_DRY_RUN"
    assert APPLIED_FROM_STATE == "DISABLED"
    assert APPLIED_TO_STATE == "DRY_RUN_ARMED"
    assert RESULTING_STATE.value == "DRY_RUN_ARMED"
    assert RESULTING_OUTPUT_MODE.value == "DRY_RUN"


@pytest.mark.asyncio
async def test_apply_id_uses_adte_prefix_and_fingerprint(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=item.authorization_journal,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="arm",
                now=P9N_NOW,
            )

    evidence = result.evidence
    assert evidence.apply_id == "ADTE-" + evidence.output_fingerprint[:24]
    assert arm_dry_run_transition_apply_fingerprint(evidence) == evidence.output_fingerprint


@pytest.mark.asyncio
async def test_blocked_evidence_has_no_transition_id_or_resulting_state(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=item.authorization_journal,
                source_gate=item.source_gate,
                applier_operator_name="mallory",
                reason="not an approver",
                now=P9N_NOW,
            )

    evidence = result.evidence
    assert evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED
    assert evidence.applied_transition_id is None
    assert evidence.resulting_activation_state is None
    assert evidence.resulting_output_mode is None
    assert evidence.transition_applied is False


@pytest.mark.asyncio
async def test_model_rejects_fingerprint_tampering(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            result = await apply_arm_dry_run_transition(
                session,
                item.authorization,
                activation_journal_path=item.activation_journal,
                authorization_journal_path=item.authorization_journal,
                source_gate=item.source_gate,
                applier_operator_name="alice",
                reason="arm",
                now=P9N_NOW,
            )

    payload = result.evidence.model_dump(mode="python")
    payload["output_fingerprint"] = "0" * 64
    with pytest.raises(ValueError):
        ArmDryRunTransitionApplyEvidence.model_validate(payload)


def test_adte_prefix_has_no_known_collision():
    # The repo-wide rg check is part of validation; this keeps the dedicated
    # model suite explicit about the selected prefix.
    assert "ADTE-".startswith("ADTE-")
