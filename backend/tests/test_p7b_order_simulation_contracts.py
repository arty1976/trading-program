from __future__ import annotations

import json

import pytest

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.portfolio.kis_virtual_order_simulation_contracts import (
    VirtualOrderSimulationContractError,
    assert_simulation_safe,
    export_simulation_json,
    render_simulation_markdown,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.tests.p7b_fixtures import result


_FORBIDDEN = ("broker_order_id", "account_no", "token", "hashkey", "tr_id", "app_secret")


def test_safe_result_passes_contract():
    assert_simulation_safe(result())


@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
    ],
)
def test_flag_true_fails_contract(field):
    payload = result().model_dump(mode="python")
    tampered = KisVirtualOrderSimulationResult.model_construct(**{**payload, field: True})
    with pytest.raises(VirtualOrderSimulationContractError):
        assert_simulation_safe(tampered)


def test_export_json_is_secret_safe():
    bundle = export_simulation_json(result())
    assert bundle["schema_version"] == "p7b.v1"
    assert_paper_ledger_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


def test_markdown_is_secret_safe():
    markdown = render_simulation_markdown(result())
    assert "# KIS Virtual Order Simulation" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered
