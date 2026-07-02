from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_multirun_persistence_models import MultirunPersistenceStatus
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7j_fixtures import readiness_bundle


@pytest.mark.asyncio
async def test_supersession_blocks_old_and_leaves_new_independently_reviewable(p7j_database):
    old, old_inputs = readiness_bundle(0)
    new, new_inputs = readiness_bundle(10)
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(old, old_inputs, now=P7I_NOW)
        await repository.record_readiness(new, new_inputs, now=P7I_NOW)
        await repository.record_review(old.readiness_id, operator_name="alice", decision="APPROVED", reason="old ready", now=P7I_NOW)
        await repository.record_supersession(old.readiness_id, new.readiness_id, operator_name="alice", reason="newer sample", now=P7I_NOW)
        old_stored = await repository.get_readiness(old.readiness_id)
        new_stored = await repository.get_readiness(new.readiness_id)
    assert old_stored.readiness_status is MultirunPersistenceStatus.SUPERSEDED
    assert new_stored.readiness_status is MultirunPersistenceStatus.NOT_READY
    assert len(new_stored.supersedes) == 1
