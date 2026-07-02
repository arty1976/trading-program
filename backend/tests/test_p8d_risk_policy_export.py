from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_risk_policy_export import (
    export_risk_policy_review_json,
    render_risk_policy_review_markdown,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)
from backend.tests.p8d_fixtures import P8D_NOW, ready_policy_evidence


@pytest.mark.asyncio
async def test_json_and_markdown_exports_are_operator_safe(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await repository.record_review(
            evidence.risk_policy_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed for activation",
            now=P8D_NOW,
        )
        stored = await repository.get_policy(evidence.risk_policy_id)
    payload = export_risk_policy_review_json(stored)
    rendered = json.dumps(payload).lower()
    markdown = render_risk_policy_review_markdown(stored)
    for forbidden in (
        "broker_order_id",
        "account_no",
        "raw_payload",
        '"tr_id"',
    ):
        assert forbidden not in rendered
    assert "order submission allowed: false" in markdown.lower()
    assert len(payload["checks"]) == 7
    assert payload["summary"]["policy_status"] == "ACTIVE_READY_CANDIDATE"
