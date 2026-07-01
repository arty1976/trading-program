from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_batch_builder import (
    VirtualOrderBatchBuildError,
    VirtualOrderBatchBuilder,
)
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatchReasonCode,
    VirtualOrderBatchStatus,
)
from backend.portfolio.kis_virtual_order_models import VirtualOrderSide
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.portfolio.kis_virtual_order_simulation_review import (
    submit_simulation_review,
)
from backend.tests.p7a_fixtures import NOW, intent, snapshot
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result
from backend.tests.p7d_fixtures import policy, valid_batch, valid_intents


def test_all_valid_intents_keep_each_p7a_boundary_blocked():
    batch = valid_batch()
    assert batch.status is VirtualOrderBatchStatus.BLOCKED
    assert all(item.boundary_decision.status.value == "BLOCKED" for item in batch.items)
    assert all(item.boundary_decision.submitted is False for item in batch.items)


def test_single_invalid_intent_rejects_entire_batch():
    intents = valid_intents() + [
        intent(ref="invalid", symbol="035420", quantity=100, price="1000000")
    ]
    batch = VirtualOrderBatchBuilder().build_from_intents(
        intents, snapshot(), policy=policy(max_batch_notional_krw="200000000"), now=NOW
    )
    assert batch.status is VirtualOrderBatchStatus.REJECTED
    assert VirtualOrderBatchReasonCode.ITEM_BOUNDARY_REJECTED.value in batch.reason_codes


def test_duplicate_client_intent_ref_rejected():
    batch = VirtualOrderBatchBuilder().build_from_intents(
        [intent(ref="same"), intent(ref="same", symbol="000660", price="500000")],
        snapshot(),
        policy=policy(),
        now=NOW,
    )
    assert "DUPLICATE_CLIENT_INTENT_REF" in batch.reason_codes


def test_duplicate_symbol_same_side_policy_is_reject():
    batch = VirtualOrderBatchBuilder().build_from_intents(
        [intent(ref="a"), intent(ref="b", price="500000")],
        snapshot(), policy=policy(), now=NOW
    )
    assert policy().duplicate_symbol_same_side_policy == "REJECT"
    assert "DUPLICATE_SYMBOL_SAME_SIDE" in batch.reason_codes


def test_same_symbol_buy_sell_conflict_has_no_netting():
    batch = VirtualOrderBatchBuilder().build_from_intents(
        [intent(ref="buy"), intent(ref="sell", side=VirtualOrderSide.SELL)],
        snapshot(), policy=policy(), now=NOW
    )
    assert policy().same_symbol_opposite_side_policy == "REJECT_NO_NETTING"
    assert "SAME_SYMBOL_SIDE_CONFLICT" in batch.reason_codes


@pytest.mark.asyncio
async def test_p7c_approved_simulation_builds_downstream_ready_batch(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await submit_simulation_review(
            repo,
            simulation_result_id=result.simulation_id,
            operator_name="operator",
            decision="APPROVED",
            reason="reconciliation verified",
            now=P7C_NOW,
        )
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    batch = VirtualOrderBatchBuilder().build_from_approved_simulations(
        [stored], snapshot(), policy=policy(), now=NOW
    )
    assert batch.source.value == "P7C_APPROVED_SIMULATIONS"
    assert batch.downstream_ready is True
    assert batch.operator_review_state.value == "APPROVED"


@pytest.mark.asyncio
async def test_p7c_missing_review_is_rejected_before_batch(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    with pytest.raises(VirtualOrderBatchBuildError, match="SIMULATION_NOT_READY"):
        VirtualOrderBatchBuilder().build_from_approved_simulations(
            [stored], snapshot(), policy=policy(), now=NOW
        )
