from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_order_batch_export import (
    export_persisted_batch_json,
    render_persisted_batch_markdown,
)
from backend.portfolio.kis_virtual_order_batch_repository import (
    VirtualOrderBatchRepository,
)
from backend.tests.p7e_fixtures import P7E_NOW, direct_batch


@pytest.mark.asyncio
async def test_json_and_markdown_exports_are_secret_safe(p7e_database):
    batch = direct_batch()
    async with p7e_database["factory"]() as session:
        repo = VirtualOrderBatchRepository(session)
        await repo.record_batch(batch, now=P7E_NOW)
        await session.commit()
        stored = await repo.get_batch(batch.batch_id, now=P7E_NOW)
    bundle = export_persisted_batch_json(stored)
    markdown = render_persisted_batch_markdown(stored)
    text = json.dumps(bundle).lower()
    assert bundle["readiness_outcome"] == "NOT_READY"
    assert "Replay audit: PASS" in markdown
    assert "Submitted: false" in markdown
    for forbidden in (
        "broker_order_id",
        "account_no",
        "token",
        "secret",
        "hashkey",
        "tr_id",
        "raw_payload",
    ):
        assert forbidden not in text
        assert forbidden not in markdown.lower()
