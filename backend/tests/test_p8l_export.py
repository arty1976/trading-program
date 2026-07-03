from __future__ import annotations

import json

import pytest

from backend.backtest.factor_adoption_export import (
    export_factor_adoption_json,
    render_factor_adoption_markdown,
    summarize_factor_comparison,
)
from backend.backtest.factor_adoption_repository import FactorAdoptionRepository
from backend.tests.p8l_fixtures import P8L_NOW, improved_evidence


@pytest.mark.asyncio
async def test_json_and_markdown_export_are_secret_safe(p8l_database):
    evidence = improved_evidence()
    async with p8l_database["factory"]() as session:
        repository = FactorAdoptionRepository(session)
        await repository.record_comparison(evidence, now=P8L_NOW)
        await repository.record_review(
            evidence.comparison_id,
            operator_name="alice",
            decision="APPROVED",
            reason="verified",
            now=P8L_NOW,
        )
        adoption = await repository.record_adoption(
            evidence.comparison_id,
            operator_name="alice",
            reason="adopt",
            now=P8L_NOW,
        )
        stored = await repository.get_comparison(evidence.comparison_id)
        payload = export_factor_adoption_json(stored)
        rendered = json.dumps(payload).lower()
        assert payload["summary"]["active_adoption_id"] == adoption.adoption_id
        assert evidence.improved_policy_fingerprint in rendered
        for forbidden in (
            "raw_payload",
            "account_no",
            '"token"',
            '"secret"',
            '"tr_id"',
            '"broker_order_id"',
        ):
            assert forbidden not in rendered

        markdown = render_factor_adoption_markdown(stored)
        assert adoption.adoption_id in markdown
        assert "grants no order permission" in markdown.lower()
        assert summarize_factor_comparison(stored)["active_adoption_count"] == 1
