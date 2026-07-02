from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_risk_policy_persistence_contracts import (
    VirtualRiskPolicyPersistenceContractError,
    assert_risk_policy_active_ready,
    assert_risk_policy_persistable,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyCheckRow,
    risk_policy_check_fingerprint,
    risk_policy_check_rows,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)
from backend.tests.p8d_fixtures import P8D_NOW, ready_policy_evidence


def test_persistable_rejects_output_fingerprint_mismatch():
    evidence = ready_policy_evidence().model_copy(
        update={"output_fingerprint": "f" * 64}
    )
    with pytest.raises(VirtualRiskPolicyPersistenceContractError, match="UNSAFE"):
        assert_risk_policy_persistable(evidence)


def test_persistable_rejects_check_row_mismatch():
    evidence = ready_policy_evidence()
    checks = risk_policy_check_rows(evidence.policy)
    flipped = checks[0]
    bad = RiskPolicyCheckRow(
        check_name=flipped.check_name,
        required=True,
        enabled=not flipped.enabled,
        check_fingerprint=risk_policy_check_fingerprint(
            flipped.check_name, True, not flipped.enabled
        ),
    )
    with pytest.raises(
        VirtualRiskPolicyPersistenceContractError, match="CHECK_ROW_MISMATCH"
    ):
        assert_risk_policy_persistable(
            evidence, expected_checks=[bad] + checks[1:]
        )


@pytest.mark.asyncio
async def test_downstream_requires_approved_active_candidate(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        stored = await repository.get_policy(evidence.risk_policy_id)
        with pytest.raises(
            VirtualRiskPolicyPersistenceContractError, match="DOWNSTREAM_NOT_READY"
        ):
            assert_risk_policy_active_ready(stored)
        await repository.record_review(
            evidence.risk_policy_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed risk policy",
            now=P8D_NOW,
        )
        stored = await repository.get_policy(evidence.risk_policy_id)
    assert_risk_policy_active_ready(stored)
    assert stored.evidence.order_submission_allowed is False
