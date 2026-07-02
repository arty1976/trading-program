from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_multirun_persistence_models import MultirunPersistenceStatus
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7j_fixtures import readiness_bundle


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_review_states(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        assert (await repository.get_readiness(evidence.readiness_id)).readiness_status is MultirunPersistenceStatus.NOT_READY
        await repository.record_review(evidence.readiness_id, operator_name="alice", decision="APPROVED", reason="reviewed evidence", now=P7I_NOW)
        assert (await repository.get_readiness(evidence.readiness_id)).readiness_status is MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
        await repository.record_review(evidence.readiness_id, operator_name="bob", decision="REJECTED", reason="risk concern", now=P7I_NOW)
        assert (await repository.get_readiness(evidence.readiness_id)).readiness_status is MultirunPersistenceStatus.FAIL


@pytest.mark.asyncio
async def test_revocation_overrides_approved_state(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        await repository.record_review(evidence.readiness_id, operator_name="alice", decision="APPROVED", reason="reviewed evidence", now=P7I_NOW)
        await repository.record_revocation(evidence.readiness_id, operator_name="alice", reason="new issue", now=P7I_NOW)
        stored = await repository.get_readiness(evidence.readiness_id)
    assert stored.readiness_status is MultirunPersistenceStatus.REVOKED
