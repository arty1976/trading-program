from __future__ import annotations

import asyncio

import pytest

from backend.portfolio.kis_virtual_readonly_contracts import (
    KisVirtualReadonlyContractError,
    assert_kis_virtual_readonly_safe,
    export_smoke_evidence_json,
    render_smoke_markdown,
)
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.portfolio.models import assert_portfolio_state_safe
from backend.tests.p6h_fixtures import AS_OF, NOW, kis_readout, ready_decision


def _result():
    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=ready_decision(),
            now=NOW,
            as_of_date=AS_OF,
            fixture_readout=kis_readout(),
        )
    )


def test_safe_result_passes_contract():
    assert_kis_virtual_readonly_safe(_result())


def test_export_json_is_secret_safe():
    bundle = export_smoke_evidence_json(_result())
    assert bundle["schema_version"] == "p6h.v1"
    assert bundle["kis_virtual_readonly_smoke"]["environment"] == "virtual"
    # raises if any secret/raw/executable field is present
    assert_portfolio_state_safe(bundle)


def test_markdown_is_operator_safe():
    result = _result()
    markdown = render_smoke_markdown(result)
    assert "# KIS Virtual Read-Only Smoke" in markdown
    assert result.result_id in markdown
    lowered = markdown.lower()
    for forbidden in ("account_no", "hashkey", "tr_id", "access_token", "appsecret"):
        assert forbidden not in lowered


def test_contract_rejects_fixture_network_calls():
    payload = _result().model_dump(mode="python")
    # Force an inconsistent object via construct (bypass validation) to prove the
    # contract layer is an independent fail-closed check.
    from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult

    tampered = KisVirtualReadonlySmokeResult.model_construct(**{**payload, "network_calls": 3})
    with pytest.raises(KisVirtualReadonlyContractError):
        assert_kis_virtual_readonly_safe(tampered)
