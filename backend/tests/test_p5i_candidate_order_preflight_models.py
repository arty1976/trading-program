from decimal import Decimal

import pytest

from backend.trading.candidate_order_preflight_models import (
    CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION,
    CandidateOrderPreflightStatus,
    assert_candidate_order_preflight_safe,
)


def test_candidate_order_preflight_schema_from_fixture(
    build_candidate_order_preflight_context,
):
    *_, snapshot = build_candidate_order_preflight_context()
    evidence = snapshot.evidence[0]
    assert snapshot.schema_version == CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
    assert snapshot.status is CandidateOrderPreflightStatus.PASS
    assert snapshot.manifest.network_calls == 0
    assert snapshot.manifest.oms_submit_attempted is False
    assert evidence.builder_status == "PASS"
    assert evidence.risk_guard_status == "PASS"
    assert evidence.next_stage_allowed is True
    assert evidence.oms_submit_allowed is False
    assert evidence.builder_notional_hint_krw > Decimal("0")


def test_candidate_order_preflight_forbids_executable_fields():
    with pytest.raises(ValueError, match="Executable field"):
        assert_candidate_order_preflight_safe({"quantity": 1})
    with pytest.raises(ValueError, match="Executable field"):
        assert_candidate_order_preflight_safe({"price": 71000})
    with pytest.raises(ValueError, match="Executable field"):
        assert_candidate_order_preflight_safe({"order_price": 71000})
    with pytest.raises(ValueError, match="Executable field"):
        assert_candidate_order_preflight_safe({"broker_order_id": "abc"})
    with pytest.raises(ValueError, match="Executable field"):
        assert_candidate_order_preflight_safe({"account_no": "123"})
    with pytest.raises(ValueError, match="Raw preflight field"):
        assert_candidate_order_preflight_safe({"raw_kis_response": {"ok": True}})
