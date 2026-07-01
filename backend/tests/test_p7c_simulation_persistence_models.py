from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect

from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    PersistedVirtualOrderSimulation,
)
from backend.tests.p7c_fixtures import persisted_simulation, simulation_result


def test_p7b_result_has_completed_status_and_limit_price():
    item = simulation_result()
    assert item.status == "COMPLETED"
    assert item.limit_price_krw > 0


def test_only_completed_result_is_valid():
    payload = simulation_result().model_dump(mode="python")
    payload["status"] = "FAILED"
    with pytest.raises(ValidationError):
        KisVirtualOrderSimulationResult.model_validate(payload)


def test_persisted_model_keeps_all_execution_flags_false():
    item = persisted_simulation()
    assert item.submitted is False
    assert item.order_endpoint_called is False
    assert item.signing_endpoint_called is False
    assert item.cash_order_endpoint_called is False
    assert item.oms_submit_attempted is False
    assert item.live_auto_enabled is False
    assert item.kis_real_order_enabled is False


def test_persisted_model_rejects_replay_mismatch():
    payload = persisted_simulation().model_dump(mode="python")
    payload["replay_fingerprint"] = "f" * 64
    with pytest.raises(ValidationError):
        PersistedVirtualOrderSimulation.model_validate(payload)


def test_persisted_model_forbids_secret_or_broker_fields():
    for field in ("broker_order_id", "account_no", "token", "secret", "hashkey", "tr_id", "raw_payload"):
        payload = persisted_simulation().model_dump(mode="python")
        payload[field] = "forbidden"
        with pytest.raises(ValidationError):
            PersistedVirtualOrderSimulation.model_validate(payload)


@pytest.mark.asyncio
async def test_p7c_tables_registered(p7c_database):
    async with p7c_database["engine"].connect() as connection:
        names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    assert {
        "kis_virtual_order_simulation_runs",
        "kis_virtual_order_simulation_reconciliations",
        "kis_virtual_order_simulation_reviews",
    } <= names
