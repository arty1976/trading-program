from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_order_simulation_export import (
    export_simulation_review_json,
    render_simulation_review_markdown,
)
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.tests.p7c_fixtures import P7C_NOW, simulation_result


@pytest.mark.asyncio
async def test_json_export_is_secret_safe(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    bundle = export_simulation_review_json(stored)
    text = json.dumps(bundle).lower()
    assert bundle["readiness_outcome"] == "MISSING_REVIEW"
    for forbidden in ("broker_order_id", "account_no", "hashkey", "tr_id", "raw_payload", "token", "secret"):
        assert forbidden not in text
    assert bundle["virtual_order_simulation"]["simulation"]["submitted"] is False


@pytest.mark.asyncio
async def test_markdown_export_contains_audit_not_secrets(p7c_database):
    result = simulation_result()
    async with p7c_database["factory"]() as session:
        repo = VirtualOrderSimulationRepository(session)
        await repo.record_simulation(result, now=P7C_NOW)
        await session.commit()
        stored = await repo.get_simulation(result.simulation_id)
    text = render_simulation_review_markdown(stored)
    assert text.startswith("# KIS Virtual Order Simulation Review")
    assert "Submitted: false" in text
    assert "RECONCILIATION_PASS" in text
    assert "broker_order_id" not in text
