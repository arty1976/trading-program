from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    VirtualOrderSimulationPersistenceContractError,
    assert_simulation_downstream_ready,
    evaluate_simulation_review_readiness,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReviewReadiness,
)
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.portfolio.kis_virtual_order_simulation_review import (
    submit_simulation_review,
)
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result


@pytest.mark.asyncio
async def test_missing_review_blocks_downstream(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    assert evaluate_simulation_review_readiness(stored) is SimulationReviewReadiness.MISSING_REVIEW
    with pytest.raises(VirtualOrderSimulationPersistenceContractError):
        assert_simulation_downstream_ready(stored)


@pytest.mark.asyncio
async def test_approved_review_is_ready(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await submit_simulation_review(
            repo,
            simulation_result_id=result.simulation_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reconciliation checked",
            now=P7C_NOW,
        )
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    assert evaluate_simulation_review_readiness(stored) is SimulationReviewReadiness.READY
    assert_simulation_downstream_ready(stored)


@pytest.mark.asyncio
async def test_rejected_review_blocks_even_after_approval(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        for operator, decision in (("alice", "APPROVED"), ("bob", "REJECTED")):
            await submit_simulation_review(
                repo,
                simulation_result_id=result.simulation_id,
                operator_name=operator,
                decision=decision,
                reason="audit",
                now=P7C_NOW,
            )
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    assert len(stored.reviews) == 2
    assert evaluate_simulation_review_readiness(stored) is SimulationReviewReadiness.REJECTED
