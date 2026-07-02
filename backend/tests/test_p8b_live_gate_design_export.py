from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_live_gate_design_export import (
    export_live_gate_design_review_json,
    render_live_gate_design_review_markdown,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8b_fixtures import ready_design


@pytest.mark.asyncio
async def test_json_and_markdown_exports_are_operator_safe(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        stored = await repository.get_design(evidence.design_id)
    payload = export_live_gate_design_review_json(stored)
    rendered = json.dumps(payload).lower()
    markdown = render_live_gate_design_review_markdown(stored)
    for forbidden in (
        "broker_order_id",
        "account_no",
        "raw_payload",
        "tr_id",
    ):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert len(payload["contract_fingerprints"]) == 8
