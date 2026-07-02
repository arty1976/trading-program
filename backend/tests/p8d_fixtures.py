from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8c_fixtures import (
    complete_policy,
    failed_design_source,
    not_ready_design_source,
    ready_design_source,
)


P8D_NOW = P7I_NOW


def ready_policy_evidence(**policy_updates):
    """RISK_POLICY_READY evidence over an approved, active design source."""
    return build_versioned_risk_policy(
        ready_design_source(),
        complete_policy(**policy_updates),
        now=P8D_NOW,
    )


def ready_policy_window(policy_version: str, start_days: int, end_days: int | None):
    effective_from = P8D_NOW + timedelta(days=start_days)
    effective_until = (
        None if end_days is None else P8D_NOW + timedelta(days=end_days)
    )
    return ready_policy_evidence(
        policy_version=policy_version,
        effective_from=effective_from,
        effective_until=effective_until,
    )


def not_ready_policy_evidence():
    """Complete policy over a NOT_READY design source stays NOT_READY."""
    return build_versioned_risk_policy(
        not_ready_design_source(),
        complete_policy(),
        now=P8D_NOW,
    )


def failed_policy_evidence():
    """Invalid threshold forces FAIL even over an approved design source."""
    return build_versioned_risk_policy(
        ready_design_source(),
        complete_policy(max_order_notional_krw=0),
        now=P8D_NOW,
    )
