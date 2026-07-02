from __future__ import annotations

import json
import pytest

from backend.portfolio.kis_virtual_multirun_export import export_multirun_readiness_json, render_multirun_readiness_markdown
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p7j_fixtures import readiness_bundle


@pytest.mark.asyncio
async def test_json_and_markdown_export_are_operator_safe(p7j_database):
    evidence, companions = readiness_bundle()
    async with p7j_database["factory"]() as session:
        repository = VirtualMultirunRepository(session)
        await repository.record_readiness(evidence, companions, now=P7I_NOW)
        stored = await repository.get_readiness(evidence.readiness_id)
    payload = export_multirun_readiness_json(stored)
    rendered = json.dumps(payload).lower()
    markdown = render_multirun_readiness_markdown(stored)
    assert "broker_order_id" not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert len(payload["run_provenance"]) == 3
