from __future__ import annotations

import json

import pytest

from backend.backtest.persistence_contracts import (
    BacktestPersistenceContractError,
    assert_walkforward_evidence_persistable,
    assert_walkforward_promotion_ready,
)
from backend.backtest.persistence_export import (
    export_walkforward_review_json,
    render_walkforward_review_markdown,
)
from backend.backtest.persistence_repository import WalkForwardRepository
from backend.tests.p8i_fixtures import P8I_NOW, robust_evidence


def test_persistable_rejects_fingerprint_mismatch():
    evidence = robust_evidence().model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(BacktestPersistenceContractError, match="UNSAFE"):
        assert_walkforward_evidence_persistable(evidence)


@pytest.mark.asyncio
async def test_export_is_secret_safe_and_downstream_gate(p8i_database):
    evidence = robust_evidence()
    async with p8i_database["factory"]() as session:
        repository = WalkForwardRepository(session)
        await repository.record_evidence(evidence, now=P8I_NOW)
        stored = await repository.get_evidence(evidence.walkforward_id)
        with pytest.raises(
            BacktestPersistenceContractError, match="DOWNSTREAM_NOT_READY"
        ):
            assert_walkforward_promotion_ready(stored)
        await repository.record_review(
            evidence.walkforward_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed for promotion",
            now=P8I_NOW,
        )
        stored = await repository.get_evidence(evidence.walkforward_id)
    assert_walkforward_promotion_ready(stored)
    payload = export_walkforward_review_json(stored)
    rendered = json.dumps(payload).lower()
    markdown = render_walkforward_review_markdown(stored)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"'):
        assert forbidden not in rendered
    assert "grants no order permission" in markdown.lower()
    assert payload["summary"]["evidence_status"] == "PROMOTION_CANDIDATE"
