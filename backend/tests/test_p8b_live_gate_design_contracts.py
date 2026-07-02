from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_live_gate_design_persistence_contracts import (
    VirtualLiveGateDesignPersistenceContractError,
    assert_live_gate_design_implementation_ready,
    assert_live_gate_design_persistable,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8b_fixtures import ready_design


def test_persistable_rejects_output_fingerprint_mismatch():
    evidence = ready_design().model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(
        VirtualLiveGateDesignPersistenceContractError, match="UNSAFE"
    ):
        assert_live_gate_design_persistable(evidence)


def test_persistable_rejects_contract_fingerprint_mismatch():
    evidence = ready_design()
    expected = assert_live_gate_design_persistable(evidence)
    expected["risk_policy_contract"] = "f" * 64
    with pytest.raises(
        VirtualLiveGateDesignPersistenceContractError,
        match="CONTRACT_FINGERPRINT_MISMATCH",
    ):
        assert_live_gate_design_persistable(
            evidence, expected_contract_fingerprints=expected
        )


@pytest.mark.asyncio
async def test_downstream_requires_approved_design_ready(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        stored = await repository.get_design(evidence.design_id)
        with pytest.raises(
            VirtualLiveGateDesignPersistenceContractError,
            match="DOWNSTREAM_NOT_READY",
        ):
            assert_live_gate_design_implementation_ready(stored)
        await repository.record_review(
            evidence.design_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed design contract",
            now=P7I_NOW,
        )
        stored = await repository.get_design(evidence.design_id)
    assert_live_gate_design_implementation_ready(stored)
    assert stored.evidence.order_submission_allowed is False
