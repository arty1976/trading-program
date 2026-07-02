from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_pretrade_risk_persistence_contracts import (
    VirtualPretradeRiskPersistenceContractError,
    assert_pretrade_risk_execution_review_ready,
    assert_pretrade_risk_persistable,
)
from backend.portfolio.kis_virtual_pretrade_risk_repository import (
    VirtualPretradeRiskRepository,
)
from backend.tests.p8f_fixtures import P8F_NOW, pass_evaluation


def test_persistable_rejects_output_fingerprint_mismatch():
    evidence = pass_evaluation().model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(VirtualPretradeRiskPersistenceContractError, match="UNSAFE"):
        assert_pretrade_risk_persistable(evidence)


@pytest.mark.parametrize(
    "field",
    [
        "order_submission_allowed",
        "submitted",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
def test_persistable_rejects_true_flag(field):
    evidence = pass_evaluation().model_copy(update={field: True})
    with pytest.raises(VirtualPretradeRiskPersistenceContractError, match="UNSAFE"):
        assert_pretrade_risk_persistable(evidence)


@pytest.mark.asyncio
async def test_downstream_requires_approved_pass(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        stored = await repository.get_evaluation(evidence.pretrade_risk_id)
        with pytest.raises(
            VirtualPretradeRiskPersistenceContractError, match="DOWNSTREAM_NOT_READY"
        ):
            assert_pretrade_risk_execution_review_ready(stored)
        await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed pre-trade risk evaluation",
            now=P8F_NOW,
        )
        stored = await repository.get_evaluation(evidence.pretrade_risk_id)
    assert_pretrade_risk_execution_review_ready(stored)
    assert stored.evidence.order_submission_allowed is False
