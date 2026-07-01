from __future__ import annotations

from datetime import timedelta

from backend.portfolio.kis_virtual_order_batch_builder import VirtualOrderBatchBuilder
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.portfolio.kis_virtual_order_simulation_review import (
    submit_simulation_review,
)
from backend.tests.p7a_fixtures import NOW, snapshot
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result
from backend.tests.p7d_fixtures import policy, valid_batch


P7E_NOW = NOW + timedelta(minutes=10)


def direct_batch():
    return valid_batch()


async def approved_source_batch(session):
    result = simulation_result()
    simulation_repo = VirtualOrderSimulationRepository(session)
    await simulation_repo.record_simulation(result, now=P7C_NOW)
    await submit_simulation_review(
        simulation_repo,
        simulation_result_id=result.simulation_id,
        operator_name="source-operator",
        decision="APPROVED",
        reason="source reconciliation approved",
        now=P7C_NOW,
    )
    stored = await simulation_repo.get_simulation(result.simulation_id)
    return VirtualOrderBatchBuilder().build_from_approved_simulations(
        [stored], snapshot(), policy=policy(), now=NOW
    )
