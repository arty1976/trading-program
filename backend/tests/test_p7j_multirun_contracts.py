from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_multirun_persistence_contracts import (
    VirtualMultirunPersistenceContractError,
    assert_multirun_downstream_review_ready,
    assert_multirun_persistable,
)
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7j_fixtures import readiness_bundle


def test_p7i_ready_evidence_and_metric_provenance_are_persistable():
    evidence, companions = readiness_bundle()
    assert_multirun_persistable(evidence, companions)


@pytest.mark.asyncio
async def test_missing_review_blocks_downstream(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        stored = await repository.get_readiness(evidence.readiness_id)
    with pytest.raises(VirtualMultirunPersistenceContractError, match="NOT_READY"):
        assert_multirun_downstream_review_ready(stored)


@pytest.mark.asyncio
async def test_approved_ready_evidence_is_review_ready_but_never_order_allowed(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await repository.record_review(
            evidence.readiness_id,
            operator_name="alice",
            decision="APPROVED",
            reason="multi-run evidence reviewed",
            now=P7I_NOW,
        )
        stored = await repository.get_readiness(evidence.readiness_id)
    assert_multirun_downstream_review_ready(stored)
    assert stored.evidence.virtual_execution_allowed is False
    assert stored.evidence.submitted is False
    assert stored.evidence.oms_submit_attempted is False
