from __future__ import annotations

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    LiveGateDesignStatus,
    kis_virtual_live_gate_design_fingerprint,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8a_fixtures import ready_operator_package


def test_design_ready_evidence_is_content_addressed_and_no_submit():
    evidence = build_virtual_live_gate_design(
        ready_operator_package(),
        now=P7I_NOW,
    )
    assert evidence.status is LiveGateDesignStatus.DESIGN_READY
    assert evidence.output_fingerprint == kis_virtual_live_gate_design_fingerprint(
        evidence
    )
    assert evidence.design_id == "VGD-" + evidence.output_fingerprint[:24]
    assert evidence.no_submit_status.design_only is True
    assert evidence.no_submit_status.grants_order_permission is False
    assert evidence.virtual_execution_allowed is False
    assert evidence.order_submission_allowed is False
    assert evidence.hashkey_allowed is False
    assert evidence.oms_submit_allowed is False


def test_same_input_produces_same_design_fingerprint():
    first = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    second = build_virtual_live_gate_design(ready_operator_package(), now=P7I_NOW)
    assert second.design_id == first.design_id
    assert second.output_fingerprint == first.output_fingerprint
