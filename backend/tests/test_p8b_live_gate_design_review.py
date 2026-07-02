from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
    VirtualLiveGateDesignRepositoryError,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8b_fixtures import failed_design, not_ready_design, ready_design


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_review_states(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        assert (
            await repository.get_design(evidence.design_id)
        ).design_status is LiveGateDesignPersistenceStatus.NOT_READY
        await repository.record_review(
            evidence.design_id,
            operator_name="alice",
            decision="APPROVED",
            reason="design reviewed",
            now=P7I_NOW,
        )
        assert (
            await repository.get_design(evidence.design_id)
        ).design_status is LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION
        await repository.record_review(
            evidence.design_id,
            operator_name="bob",
            decision="REJECTED",
            reason="risk contract concern",
            now=P7I_NOW,
        )
        assert (
            await repository.get_design(evidence.design_id)
        ).design_status is LiveGateDesignPersistenceStatus.FAIL


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [not_ready_design, failed_design])
async def test_non_ready_design_cannot_be_approved(p8b_database, factory):
    evidence = factory()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        with pytest.raises(
            VirtualLiveGateDesignRepositoryError,
            match="NOT_APPROVAL_CANDIDATE",
        ):
            await repository.record_review(
                evidence.design_id,
                operator_name="alice",
                decision="APPROVED",
                reason="cannot approve incomplete design",
                now=P7I_NOW,
            )


@pytest.mark.asyncio
async def test_revocation_overrides_approved_state_and_is_idempotent(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        await repository.record_review(
            evidence.design_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P7I_NOW,
        )
        first = await repository.record_revocation(
            evidence.design_id,
            operator_name="alice",
            reason="policy changed",
            now=P7I_NOW,
        )
        second = await repository.record_revocation(
            evidence.design_id,
            operator_name="alice",
            reason="policy changed",
            now=P7I_NOW,
        )
        stored = await repository.get_design(evidence.design_id)
    assert first == second
    assert stored.design_status is LiveGateDesignPersistenceStatus.REVOKED


@pytest.mark.asyncio
async def test_supersession_blocks_old_and_new_requires_own_review(p8b_database):
    old = ready_design(0)
    new = ready_design(10)
    assert old.design_id != new.design_id
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(old, now=P7I_NOW)
        await repository.record_design(new, now=P7I_NOW)
        await repository.record_review(
            old.design_id,
            operator_name="alice",
            decision="APPROVED",
            reason="old reviewed",
            now=P7I_NOW,
        )
        await repository.record_supersession(
            old.design_id,
            new.design_id,
            operator_name="alice",
            reason="new policy revision",
            now=P7I_NOW,
        )
        old_stored = await repository.get_design(old.design_id)
        new_stored = await repository.get_design(new.design_id)
    assert old_stored.design_status is LiveGateDesignPersistenceStatus.SUPERSEDED
    assert new_stored.design_status is LiveGateDesignPersistenceStatus.NOT_READY
    assert len(new_stored.supersedes) == 1
