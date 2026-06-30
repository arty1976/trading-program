from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadout,
    KisVirtualReadonlySmokeResult,
    KisVirtualReadonlyStatus,
    KisVirtualSmokeMode,
    kis_virtual_readonly_result_fingerprint,
)
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.tests.p6h_fixtures import AS_OF, NOW, kis_readout, ready_decision


def _result():
    import asyncio

    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=ready_decision(),
            now=NOW,
            as_of_date=AS_OF,
            fixture_readout=kis_readout(),
        )
    )


def test_readout_parses_and_is_safe():
    readout = KisVirtualReadout.model_validate(kis_readout())
    assert readout.environment == "virtual"
    assert readout.positions[0].held_shares == 100


def test_readout_rejects_naive_observed_at():
    with pytest.raises(ValidationError):
        KisVirtualReadout.model_validate(kis_readout(observed_at="2026-06-30T17:00:00"))


def test_readout_rejects_extra_field():
    with pytest.raises(ValidationError):
        KisVirtualReadout.model_validate(kis_readout(tr_id="VTTC8434R"))


def test_smoke_result_fingerprint_and_id_self_consistent():
    result = _result()
    assert result.result_id == "KVS-" + result.output_fingerprint[:24]
    assert kis_virtual_readonly_result_fingerprint(result) == result.output_fingerprint
    assert result.status is KisVirtualReadonlyStatus.PASS
    assert result.schema_version == "p6h.v1"


def test_smoke_result_rejects_tamper():
    payload = _result().model_dump(mode="python")
    payload["position_count"] = 999
    with pytest.raises(ValidationError):
        KisVirtualReadonlySmokeResult.model_validate(payload)


def test_fixture_pass_requires_zero_network_calls():
    payload = _result().model_dump(mode="python")
    payload["network_calls"] = 1
    with pytest.raises(ValidationError):
        KisVirtualReadonlySmokeResult.model_validate(payload)


def test_real_pass_cannot_carry_portfolio_state():
    payload = _result().model_dump(mode="python")
    payload["mode"] = KisVirtualSmokeMode.REAL.value
    # portfolio_state_status is set by the fixture path; REAL+PASS must reject it
    with pytest.raises(ValidationError):
        KisVirtualReadonlySmokeResult.model_validate(payload)
