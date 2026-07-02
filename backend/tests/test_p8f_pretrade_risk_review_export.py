from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_pretrade_risk_review_export import (
    export_pretrade_risk_review_json,
    render_pretrade_risk_review_markdown,
)
from backend.portfolio.kis_virtual_pretrade_risk_repository import (
    VirtualPretradeRiskRepository,
)
from backend.tests.p8f_fixtures import P8F_NOW, pass_evaluation


@pytest.mark.asyncio
async def test_json_and_markdown_exports_are_operator_safe(p8f_database):
    evidence = pass_evaluation()
    async with p8f_database["factory"]() as session:
        repository = VirtualPretradeRiskRepository(session)
        await repository.record_evaluation(evidence, now=P8F_NOW)
        await repository.record_review(
            evidence.pretrade_risk_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed for execution",
            now=P8F_NOW,
        )
        stored = await repository.get_evaluation(evidence.pretrade_risk_id)
    payload = export_pretrade_risk_review_json(stored)
    rendered = json.dumps(payload).lower()
    markdown = render_pretrade_risk_review_markdown(stored)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"'):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert payload["summary"]["evaluation_status"] == "EXECUTION_REVIEW_CANDIDATE"
