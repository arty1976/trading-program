from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    CandidateShadowMultidayContractError,
    assert_candidate_shadow_multiday_payload_safe,
    assert_candidate_shadow_multiday_safe,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import permissive_multiday_config, stored_window


@pytest.mark.asyncio
async def test_safe_evidence_preserves_all_no_submit_boundaries(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2), permissive_multiday_config(base, count=2), now=P8O_NOW
    )
    assert_candidate_shadow_multiday_safe(evidence)
    assert evidence.network_calls == 0
    assert not any(
        getattr(evidence, key)
        for key in (
            "virtual_execution_allowed",
            "order_submission_allowed",
            "hashkey_allowed",
            "signing_allowed",
            "cash_order_allowed",
            "oms_submit_allowed",
            "submitted",
            "order_endpoint_called",
            "signing_endpoint_called",
            "cash_order_endpoint_called",
            "oms_submit_attempted",
            "live_auto_enabled",
            "kis_real_order_enabled",
        )
    )


@pytest.mark.parametrize(
    "unsafe",
    [
        {"raw": "x"},
        {"account": "x"},
        {"token": "x"},
        {"secret": "x"},
        {"hashkey": "x"},
        {"tr_id": "x"},
        {"broker_order_id": "x"},
        {"submitted": True},
    ],
)
def test_unsafe_or_executable_payload_is_rejected(unsafe):
    with pytest.raises(CandidateShadowMultidayContractError, match="P8P_UNSAFE_PAYLOAD"):
        assert_candidate_shadow_multiday_payload_safe(unsafe)


@pytest.mark.asyncio
async def test_true_no_submit_flag_is_rejected(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 1), permissive_multiday_config(base, count=1), now=P8O_NOW
    ).model_copy(update={"submitted": True})
    with pytest.raises(CandidateShadowMultidayContractError):
        assert_candidate_shadow_multiday_safe(evidence)
