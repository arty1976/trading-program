from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.kis_virtual_evidence_contracts import (
    KisVirtualEvidenceContractError,
    assert_kis_virtual_readonly_evidence_safe,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult
from backend.tests.p6i_fixtures import (
    NOW,
    build_snapshot,
    fixture_smoke_result,
    kis_readout,
    mint_real_result,
    real_smoke_result,
)


def test_safe_fixture_evidence_passes():
    smoke = fixture_smoke_result()
    snapshot = build_snapshot()
    assert_kis_virtual_readonly_evidence_safe(smoke, snapshot, now=NOW)


def test_order_or_signing_flag_true_fails():
    smoke = fixture_smoke_result()
    tampered = KisVirtualReadonlySmokeResult.model_construct(
        **{**smoke.model_dump(mode="python"), "order_endpoint_called": True}
    )
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_readonly_evidence_safe(tampered)


def test_oms_submit_flag_true_fails():
    smoke = fixture_smoke_result()
    tampered = KisVirtualReadonlySmokeResult.model_construct(
        **{**smoke.model_dump(mode="python"), "oms_submit_attempted": True}
    )
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_readonly_evidence_safe(tampered)


def test_fingerprint_mismatch_fails():
    smoke = fixture_smoke_result()
    other_snapshot = build_snapshot(
        kis_readout(
            positions=[
                {
                    "symbol": "005930",
                    "name": "Samsung",
                    "held_shares": 50,
                    "market_value_krw": "6000000",
                    "sector": "TECH",
                    "theme": "AI",
                }
            ]
        )
    )
    with pytest.raises(KisVirtualEvidenceContractError) as exc:
        assert_kis_virtual_readonly_evidence_safe(smoke, other_snapshot, now=NOW)
    assert "FINGERPRINT_MISMATCH" in str(exc.value)


def test_stale_snapshot_fails():
    smoke = fixture_smoke_result()
    snapshot = build_snapshot()
    with pytest.raises(KisVirtualEvidenceContractError) as exc:
        assert_kis_virtual_readonly_evidence_safe(
            smoke, snapshot, now=NOW + timedelta(hours=5)
        )
    assert "STALE" in str(exc.value)


def test_real_carrying_snapshot_fails():
    real = real_smoke_result()
    snapshot = build_snapshot()
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_readonly_evidence_safe(real, snapshot, now=NOW)


def test_unexpected_network_calls_fail():
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_readonly_evidence_safe(mint_real_result(network_calls=0))
    with pytest.raises(KisVirtualEvidenceContractError):
        assert_kis_virtual_readonly_evidence_safe(mint_real_result(network_calls=99))


def test_in_range_real_network_calls_pass():
    assert_kis_virtual_readonly_evidence_safe(mint_real_result(network_calls=2))
