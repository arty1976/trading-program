"""Deterministic builders shared by P7F execution-plan tests.

Building a P7E READY ``StoredVirtualOrderBatch`` requires the P7C simulation
repository and the P7E batch repository, so the stored batches are assembled
once at import (outside any running event loop) and cached.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.db.base import Base
import backend.db.models  # noqa: F401 - register ORM metadata
from backend.portfolio.kis_virtual_order_batch_builder import VirtualOrderBatchBuilder
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    StoredVirtualOrderBatch,
)
from backend.portfolio.kis_virtual_order_batch_repository import (
    VirtualOrderBatchRepository,
)
from backend.portfolio.kis_virtual_order_boundary import (
    evaluate_virtual_order_boundary,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderIntent,
    VirtualOrderSide,
)
from backend.portfolio.kis_virtual_order_simulation_bridge import simulate_virtual_order
from backend.portfolio.kis_virtual_order_simulation_models import SimulationFillMode
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.portfolio.kis_virtual_order_simulation_review import (
    submit_simulation_review,
)
from backend.portfolio.kis_virtual_batch_execution_planner import (
    build_batch_execution_plan,
)
from backend.tests.p7a_fixtures import NOW, snapshot
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result
from backend.tests.p7d_fixtures import policy, valid_batch


def _mk_simulation(side: VirtualOrderSide, symbol: str, qty: int, price: str):
    order_intent = VirtualOrderIntent(
        client_intent_ref=f"{side.value}-{symbol}",
        symbol=symbol,
        side=side,
        quantity=qty,
        limit_price_krw=Decimal(price),
        intended_notional_krw=Decimal(price) * qty,
    )
    decision = evaluate_virtual_order_boundary(order_intent, snapshot(), now=NOW)
    assert decision.status.value == "BLOCKED", decision.reason_codes
    return simulate_virtual_order(
        decision,
        paper_session_id="PS-" + "c" * 24,
        fill_mode=SimulationFillMode.FULL,
        now=NOW,
    )


async def _build(*, source: str, review: str | None, multi: bool) -> StoredVirtualOrderBatch:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        if source == "P7C":
            simulation_repo = VirtualOrderSimulationRepository(session)
            if multi:
                results = [
                    _mk_simulation(VirtualOrderSide.BUY, "000660", 1, "500000"),
                    _mk_simulation(VirtualOrderSide.SELL, "005930", 2, "100000"),
                ]
            else:
                results = [simulation_result()]
            stored_sims = []
            for result in results:
                await simulation_repo.record_simulation(result, now=P7C_NOW)
                await submit_simulation_review(
                    simulation_repo,
                    simulation_result_id=result.simulation_id,
                    operator_name="source-operator",
                    decision="APPROVED",
                    reason="source reconciliation approved",
                    now=P7C_NOW,
                )
                stored_sims.append(
                    await simulation_repo.get_simulation(result.simulation_id)
                )
            batch = VirtualOrderBatchBuilder().build_from_approved_simulations(
                stored_sims, snapshot(), policy=policy(), now=NOW
            )
        else:
            batch = valid_batch()

        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=NOW)
        await session.commit()
        if review is not None:
            await repo.record_review(
                batch.batch_id,
                operator_name="batch-operator",
                decision=review,
                reason="batch approved",
                now=NOW,
            )
            await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=NOW)
    await engine.dispose()
    assert stored is not None
    return stored


_READY = asyncio.run(_build(source="P7C", review="APPROVED", multi=True))
_READY_SINGLE = asyncio.run(_build(source="P7C", review="APPROVED", multi=False))
_REVIEW_ONLY = asyncio.run(_build(source="P7A", review="APPROVED", multi=False))
_NOT_READY = asyncio.run(_build(source="P7C", review=None, multi=False))
_FAIL = asyncio.run(_build(source="P7C", review="REJECTED", multi=False))


def ready_stored() -> StoredVirtualOrderBatch:
    return _READY


def ready_single_stored() -> StoredVirtualOrderBatch:
    return _READY_SINGLE


def review_only_stored() -> StoredVirtualOrderBatch:
    return _REVIEW_ONLY


def not_ready_stored() -> StoredVirtualOrderBatch:
    return _NOT_READY


def fail_stored() -> StoredVirtualOrderBatch:
    return _FAIL


def plan(**kwargs):
    return build_batch_execution_plan(ready_stored(), now=NOW, **kwargs)
