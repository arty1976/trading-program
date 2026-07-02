from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    LiveGateDesignPolicy,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import ready_operator_package


def ready_design(offset: int = 0):
    package = ready_operator_package()
    policy = (
        LiveGateDesignPolicy()
        if offset == 0
        else LiveGateDesignPolicy(
            expected_package_fingerprint=package.output_fingerprint
        )
    )
    return build_virtual_live_gate_design(
        package,
        policy=policy,
        now=P7I_NOW + timedelta(minutes=offset),
    )


def not_ready_design():
    return build_virtual_live_gate_design(
        ready_operator_package(),
        policy=LiveGateDesignPolicy(kill_switch_contract_defined=False),
        now=P7I_NOW,
    )


def failed_design():
    return build_virtual_live_gate_design(
        ready_operator_package(),
        policy=LiveGateDesignPolicy(oms_state_machine_defined=False),
        now=P7I_NOW,
    )
