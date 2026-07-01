from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_order_batch_contracts import (
    VirtualOrderBatchContractError,
    assert_batch_ready_for_downstream,
    assert_batch_ready_for_simulation,
    assert_virtual_order_batch_safe,
    export_virtual_order_batch_json,
    render_virtual_order_batch_markdown,
)
from backend.tests.p7d_fixtures import valid_batch


def test_valid_p7a_batch_is_safe_and_simulation_ready():
    batch = valid_batch()
    assert_virtual_order_batch_safe(batch)
    assert_batch_ready_for_simulation(batch)


def test_missing_operator_review_blocks_downstream():
    with pytest.raises(VirtualOrderBatchContractError, match="OPERATOR_REVIEW_MISSING"):
        assert_batch_ready_for_downstream(valid_batch())


def test_execution_flag_tamper_is_unsafe():
    batch = valid_batch().model_copy(update={"submitted": True})
    with pytest.raises(VirtualOrderBatchContractError, match="BATCH_UNSAFE"):
        assert_virtual_order_batch_safe(batch)


def test_json_and_markdown_exports_are_operator_safe():
    batch = valid_batch()
    bundle = export_virtual_order_batch_json(batch)
    markdown = render_virtual_order_batch_markdown(batch)
    assert bundle["kis_virtual_order_batch"]["submitted"] is False
    assert "READY_FOR_SIMULATION" in markdown
    assert "Submitted: false" in markdown
    for forbidden in ("broker_order_id", "account_no", "hashkey", "tr_id", "raw_payload"):
        assert forbidden not in markdown
