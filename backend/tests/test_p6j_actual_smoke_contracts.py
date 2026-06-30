from __future__ import annotations

import json

import pytest

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_actual_smoke_contracts import (
    KisVirtualActualSmokeContractError,
    assert_actual_smoke_recordable,
    assert_actual_smoke_safe,
    export_actual_smoke_json,
    render_actual_smoke_markdown,
)
from backend.portfolio.kis_virtual_actual_smoke_models import (
    KisVirtualActualSmokeResult,
)
from backend.tests.p6j_fixtures import FakeReadOnlySource, pass_result, run_actual


_FORBIDDEN = ("account_no", "hashkey", "tr_id", "app_secret", "access_token", "broker_order_id")


def test_safe_pass_result_passes_contract():
    result = pass_result()
    assert_actual_smoke_safe(result)
    assert_actual_smoke_recordable(result)


def test_order_endpoint_flag_true_fails_contract():
    payload = pass_result().model_dump(mode="python")
    tampered = KisVirtualActualSmokeResult.model_construct(
        **{**payload, "order_endpoint_called": True}
    )
    with pytest.raises(KisVirtualActualSmokeContractError):
        assert_actual_smoke_safe(tampered)


def test_signing_endpoint_flag_true_fails_contract():
    payload = pass_result().model_dump(mode="python")
    tampered = KisVirtualActualSmokeResult.model_construct(
        **{**payload, "signing_endpoint_called": True}
    )
    with pytest.raises(KisVirtualActualSmokeContractError):
        assert_actual_smoke_safe(tampered)


def test_oms_submit_flag_true_fails_contract():
    payload = pass_result().model_dump(mode="python")
    tampered = KisVirtualActualSmokeResult.model_construct(
        **{**payload, "oms_submit_attempted": True}
    )
    with pytest.raises(KisVirtualActualSmokeContractError):
        assert_actual_smoke_safe(tampered)


def test_failure_result_is_not_recordable():
    failed = run_actual(query_source=FakeReadOnlySource(positions=[], open_orders=[]), approved=True, confirmed=True)
    assert_actual_smoke_safe(failed)  # safe to store as evidence
    with pytest.raises(KisVirtualActualSmokeContractError):
        assert_actual_smoke_recordable(failed)  # but not promotable


def test_export_json_is_secret_safe():
    result = pass_result()
    bundle = export_actual_smoke_json(result)
    assert bundle["schema_version"] == "p6j.v1"
    assert_portfolio_state_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


def test_markdown_is_secret_safe():
    markdown = render_actual_smoke_markdown(pass_result())
    assert "# KIS Virtual Actual Read-Only Smoke" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered
