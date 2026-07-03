from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    build_candidate_shadow_multiday_evidence,
)
from backend.portfolio.factor_candidate_shadow_multiday_export import (
    export_candidate_shadow_multiday_json,
    render_candidate_shadow_multiday_markdown,
)
from backend.tests.p8o_fixtures import P8O_NOW, shadow_evidence
from backend.tests.p8p_fixtures import permissive_multiday_config, stored_window


@pytest.mark.asyncio
async def test_json_and_markdown_exports_are_secret_safe(p8o_database):
    async with p8o_database["factory"]() as session:
        base = await shadow_evidence(session)
    evidence = build_candidate_shadow_multiday_evidence(
        stored_window(base, 2), permissive_multiday_config(base, count=2), now=P8O_NOW
    )
    payload = export_candidate_shadow_multiday_json(evidence)
    markdown = render_candidate_shadow_multiday_markdown(evidence)
    serialized = json.dumps(payload).lower()
    assert payload["candidate_shadow_multiday_aggregation"]["network_calls"] == 0
    assert "review-only" in markdown
    for forbidden in ("account_no", '"token"', '"secret"', '"raw"', "broker_order_id"):
        assert forbidden not in serialized
