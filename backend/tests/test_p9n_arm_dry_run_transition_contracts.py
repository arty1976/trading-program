from __future__ import annotations

import inspect

import pytest

from backend.portfolio.factor_candidate_arm_dry_run_transition_contracts import (
    CandidateArmDryRunTransitionContractError,
    assert_arm_dry_run_transition_applied,
    assert_arm_dry_run_transition_apply_safe,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyStatus,
)
from backend.tests.p9n_fixtures import (
    P9N_NOW,
    authorized_arm_dry_run_apply_context,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_applier import (
    apply_arm_dry_run_transition,
)


pytestmark = pytest.mark.asyncio


async def test_applied_contract_requires_real_arm_dry_run(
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

    assert_arm_dry_run_transition_apply_safe(result.evidence)
    assert_arm_dry_run_transition_applied(result.evidence)


async def test_blocked_evidence_is_safe_but_not_applied(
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

    assert result.evidence.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLY_BLOCKED
    assert_arm_dry_run_transition_apply_safe(result.evidence)
    with pytest.raises(CandidateArmDryRunTransitionContractError):
        assert_arm_dry_run_transition_applied(result.evidence)


async def test_contract_rejects_broad_activation_or_order_flags(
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

    for field in ("activation_applied", "shadow_activated", "kis_path_allowed"):
        with pytest.raises(Exception):
            payload = result.evidence.model_dump(mode="python")
            payload[field] = True
            assert_arm_dry_run_transition_apply_safe(
                result.evidence.__class__.model_validate(payload)
            )


async def test_forbidden_requests_rejected_before_mutation(
    p9b_database, p9l_database, tmp_path
):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )
            with pytest.raises(Exception) as exc:
                await apply_arm_dry_run_transition(
                    session,
                    item.authorization,
                    activation_journal_path=item.activation_journal,
                    authorization_journal_path=item.authorization_journal,
                    source_gate=item.source_gate,
                    applier_operator_name="alice",
                    reason="arm",
                    now=P9N_NOW,
                    order_intent_requested=True,
                )

    assert "ORDER_INTENT" in str(exc.value)


async def test_no_order_oms_kis_broker_symbols_in_p9n_modules():
    import backend.portfolio.factor_candidate_arm_dry_run_transition_applier as applier
    import backend.portfolio.factor_candidate_arm_dry_run_transition_contracts as contracts
    import backend.portfolio.factor_candidate_arm_dry_run_transition_manifest as manifest

    for module in (applier, contracts, manifest):
        source = inspect.getsource(module)
        for banned in ("submit_order", "place_order", "OMSClient", "KISClient"):
            assert banned not in source
