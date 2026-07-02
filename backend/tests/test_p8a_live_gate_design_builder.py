from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    VirtualLiveGateDesignBuildError,
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    REQUIRED_RISK_CHECKS,
    DesignContractStatus,
    LiveGateDesignPolicy,
    LiveGateDesignStatus,
    OmsDesignState,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import (
    not_eligible_operator_package,
    ready_operator_package,
    revoked_operator_package,
    superseded_operator_package,
)


def test_p7k_ready_package_produces_design_ready():
    evidence = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    assert evidence.status is LiveGateDesignStatus.DESIGN_READY
    assert evidence.risk_policy_contract.missing_checks == []
    assert evidence.oms_boundary_contract.status is DesignContractStatus.PASS


@pytest.mark.parametrize(
    "package_factory",
    [
        not_eligible_operator_package,
        revoked_operator_package,
        superseded_operator_package,
    ],
)
def test_non_ready_or_inactive_package_is_not_ready(package_factory):
    evidence = build_virtual_live_gate_design(package_factory(), now=P7I_NOW)
    assert evidence.status is LiveGateDesignStatus.NOT_READY
    assert evidence.order_submission_allowed is False


def test_missing_required_risk_check_is_not_ready():
    policy = LiveGateDesignPolicy(
        defined_risk_checks=list(REQUIRED_RISK_CHECKS[:-1])
    )
    evidence = build_virtual_live_gate_design(
        ready_operator_package(), policy=policy, now=P7I_NOW
    )
    assert evidence.status is LiveGateDesignStatus.NOT_READY
    assert evidence.risk_policy_contract.missing_checks == ["stale_quote_check"]


def test_required_oms_state_violation_is_fail():
    policy = LiveGateDesignPolicy(
        oms_states=[OmsDesignState.CREATED, OmsDesignState.RISK_CHECKED]
    )
    evidence = build_virtual_live_gate_design(
        ready_operator_package(), policy=policy, now=P7I_NOW
    )
    assert evidence.status is LiveGateDesignStatus.FAIL
    assert evidence.oms_boundary_contract.status is DesignContractStatus.VIOLATION


@pytest.mark.parametrize(
    "state",
    [OmsDesignState.SUBMITTED, OmsDesignState.ACKNOWLEDGED, OmsDesignState.FILLED],
)
def test_forbidden_runtime_oms_state_is_fail(state):
    policy = LiveGateDesignPolicy(
        oms_states=[
            OmsDesignState.CREATED,
            OmsDesignState.RISK_CHECKED,
            OmsDesignState.APPROVED_FOR_SUBMISSION,
            state,
        ]
    )
    evidence = build_virtual_live_gate_design(
        ready_operator_package(), policy=policy, now=P7I_NOW
    )
    assert evidence.status is LiveGateDesignStatus.FAIL
    assert state in evidence.oms_boundary_contract.forbidden_runtime_states_present


def test_missing_kill_switch_contract_is_not_ready():
    evidence = build_virtual_live_gate_design(
        ready_operator_package(),
        policy=LiveGateDesignPolicy(kill_switch_contract_defined=False),
        now=P7I_NOW,
    )
    assert evidence.status is LiveGateDesignStatus.NOT_READY
    assert evidence.kill_switch_contract.status is DesignContractStatus.MISSING


def test_expected_package_fingerprint_mismatch_is_fail():
    evidence = build_virtual_live_gate_design(
        ready_operator_package(),
        policy=LiveGateDesignPolicy(expected_package_fingerprint="f" * 64),
        now=P7I_NOW,
    )
    assert evidence.status is LiveGateDesignStatus.FAIL


def test_naive_time_is_rejected():
    with pytest.raises(VirtualLiveGateDesignBuildError, match="TIME_NOT_AWARE"):
        build_virtual_live_gate_design(
            ready_operator_package(), now=P7I_NOW.replace(tzinfo=None)
        )
