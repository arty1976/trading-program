from __future__ import annotations

import json

import pytest

from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_evidence_export import (
    export_evidence_json,
    render_evidence_markdown,
)
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_operator_review import submit_operator_review
from backend.tests.p6i_fixtures import NOW, build_snapshot, fixture_smoke_result


_FORBIDDEN = ("account_no", "hashkey", "tr_id", "access_token", "app_secret", "broker_order_id")


async def _stored(session):
    repo = KisVirtualEvidenceRepository(session)
    smoke = fixture_smoke_result()
    await repo.record_smoke_run(smoke, portfolio_snapshot=build_snapshot(), now=NOW)
    await submit_operator_review(
        repo,
        smoke_result_id=smoke.result_id,
        operator_name="alice",
        decision="APPROVED",
        reason="verified",
        now=NOW,
    )
    await session.commit()
    return await repo.get_smoke_run(smoke.result_id)


@pytest.mark.asyncio
async def test_json_export_is_secret_safe(p6i_database):
    async with p6i_database["factory"]() as session:
        stored = await _stored(session)
    bundle = export_evidence_json(stored)
    assert bundle["schema_version"] == "p6i.v1"
    assert bundle["readiness_outcome"] == "READY"
    assert bundle["kis_virtual_evidence"]["smoke_result_id"] == stored.smoke_result_id
    # raises if any secret/raw/order field is present
    assert_portfolio_state_safe(bundle)
    serialized = json.dumps(bundle).lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in serialized


@pytest.mark.asyncio
async def test_markdown_export_is_secret_safe(p6i_database):
    async with p6i_database["factory"]() as session:
        stored = await _stored(session)
    markdown = render_evidence_markdown(stored)
    assert "# KIS Virtual Read-Only Evidence" in markdown
    assert stored.smoke_result_id in markdown
    assert "READY" in markdown
    lowered = markdown.lower()
    for forbidden in _FORBIDDEN:
        assert forbidden not in lowered
