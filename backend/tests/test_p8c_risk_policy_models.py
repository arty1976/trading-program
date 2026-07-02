from __future__ import annotations

from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    RiskPolicyStatus,
    kis_virtual_risk_policy_fingerprint,
    versioned_risk_policy_fingerprint,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8c_fixtures import complete_policy, ready_design_source


def test_policy_fingerprint_is_deterministic():
    first = complete_policy(allowed_market_sessions=["krx_regular", "NXT_REGULAR"])
    second = complete_policy(allowed_market_sessions=["NXT_REGULAR", "KRX_REGULAR"])
    assert versioned_risk_policy_fingerprint(first) == versioned_risk_policy_fingerprint(second)


def test_ready_evidence_is_content_addressed_and_no_submit():
    evidence = build_versioned_risk_policy(
        ready_design_source(), complete_policy(), now=P7I_NOW
    )
    assert evidence.status is RiskPolicyStatus.RISK_POLICY_READY
    assert evidence.risk_policy_id == "VRP-" + evidence.output_fingerprint[:24]
    assert kis_virtual_risk_policy_fingerprint(evidence) == evidence.output_fingerprint
    assert evidence.order_submission_allowed is False
    assert evidence.submitted is False
