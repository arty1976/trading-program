from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
    render_candidate_canary_execution_markdown,
)
from backend.portfolio.factor_candidate_canary_execution_runner import run_candidate_scoring_canary_execution
from backend.tests.p8o_fixtures import P8O_NOW
from backend.tests.p8r_execution_fixtures import execution_context


@pytest.mark.asyncio
async def test_exports_are_secret_safe_and_no_apply(p8o_database):
    plan, days, config = await execution_context(p8o_database)
    evidence = run_candidate_scoring_canary_execution(plan, days, config, now=P8O_NOW)
    payload = export_candidate_canary_execution_json(evidence)
    markdown = render_candidate_canary_execution_markdown(evidence)
    serialized = json.dumps(payload).lower()
    assert payload["candidate_scoring_canary_execution"]["network_calls"] == 0
    assert "no ranking" in markdown.lower()
    for forbidden in ("account_no", '"token"', '"secret"', '"raw"', "broker_order_id"):
        assert forbidden not in serialized
