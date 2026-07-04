from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_canary_builder import (
    build_candidate_scoring_canary_plan,
)
from backend.portfolio.factor_candidate_canary_export import (
    export_candidate_scoring_canary_json,
    render_candidate_scoring_canary_markdown,
)
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8q_fixtures import canary_config, canary_source


@pytest.mark.asyncio
async def test_json_and_markdown_are_secret_safe_and_design_only(p8o_database):
    source = await canary_source(p8o_database)
    evidence = build_candidate_scoring_canary_plan(
        source, canary_config(source), now=P8O_NOW
    )
    payload = export_candidate_scoring_canary_json(evidence)
    markdown = render_candidate_scoring_canary_markdown(evidence)
    serialized = json.dumps(payload).lower()
    assert payload["candidate_scoring_canary_plan"]["network_calls"] == 0
    assert "design evidence only" in markdown
    assert "replacement allowed: false" in markdown
    for forbidden in ("account_no", '"token"', '"secret"', '"raw"', "broker_order_id"):
        assert forbidden not in serialized
