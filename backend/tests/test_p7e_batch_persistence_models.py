from __future__ import annotations

import pytest
from pydantic import ValidationError
from sqlalchemy import inspect

from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchReviewDecision,
    VirtualOrderBatchReview,
    virtual_order_batch_review_fingerprint,
)
from backend.tests.p7e_fixtures import P7E_NOW, direct_batch


def test_p7d_batch_retains_false_execution_flags():
    batch = direct_batch()
    assert batch.submitted is False
    assert batch.order_endpoint_called is False
    assert batch.signing_endpoint_called is False
    assert batch.cash_order_endpoint_called is False
    assert batch.oms_submit_attempted is False
    assert batch.live_auto_enabled is False
    assert batch.kis_real_order_enabled is False


def test_review_is_content_addressed():
    payload = {
        "batch_id": direct_batch().batch_id,
        "operator_name": "alice",
        "decision": BatchReviewDecision.APPROVED,
        "reason": "checked",
        "reviewed_at": P7E_NOW,
    }
    fingerprint = virtual_order_batch_review_fingerprint(payload)
    review = VirtualOrderBatchReview(
        review_id="VBREV-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        **payload,
    )
    assert review.review_id.endswith(fingerprint[:24])


def test_review_forbids_secret_fields():
    payload = {
        "review_id": "VBREV-" + "a" * 24,
        "batch_id": direct_batch().batch_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "checked",
        "reviewed_at": P7E_NOW,
        "output_fingerprint": "a" * 64,
        "token": "unsafe",
    }
    with pytest.raises(ValidationError):
        VirtualOrderBatchReview.model_validate(payload)


@pytest.mark.asyncio
async def test_013_tables_registered(p7e_database):
    async with p7e_database["engine"].connect() as connection:
        names = await connection.run_sync(lambda sync: set(inspect(sync).get_table_names()))
    assert {
        "kis_virtual_order_batches",
        "kis_virtual_order_batch_items",
        "kis_virtual_order_batch_reviews",
    } <= names
