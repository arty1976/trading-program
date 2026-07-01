from __future__ import annotations

import json

import pytest

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    VirtualMultirunReadinessContractError,
    assert_multirun_input_safe,
    assert_multirun_readiness_safe,
    assert_virtual_execution_review_ready,
    export_multirun_readiness_json,
    render_multirun_readiness_markdown,
)
from backend.tests.p7i_fixtures import P7I_NOW, readiness_input, ready_inputs


def test_ready_contract_passes_but_execution_remains_disabled():
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    assert_virtual_execution_review_ready(evidence)
    assert evidence.virtual_execution_allowed is False


def test_not_ready_contract_blocks_downstream():
    evidence = build_multirun_readiness([readiness_input(0)], now=P7I_NOW)
    with pytest.raises(VirtualMultirunReadinessContractError, match="NOT_REVIEW_READY"):
        assert_virtual_execution_review_ready(evidence)


def test_ledger_replay_mismatch_is_unsafe():
    value = readiness_input(0)
    promotion = value.promotion.model_copy(update={"replay_fingerprint": "f" * 64})
    unsafe = value.model_copy(update={"promotion": promotion})
    with pytest.raises(VirtualMultirunReadinessContractError, match="INPUT_UNSAFE"):
        assert_multirun_input_safe(unsafe)


@pytest.mark.parametrize(
    "field",
    [
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
    ],
)
def test_true_source_execution_flags_are_unsafe(field):
    value = readiness_input(0)
    promotion = value.promotion.model_copy(update={field: True})
    unsafe = value.model_copy(update={"promotion": promotion})
    with pytest.raises(VirtualMultirunReadinessContractError, match="INPUT_UNSAFE"):
        assert_multirun_input_safe(unsafe)


def test_readiness_output_fingerprint_tamper_is_unsafe():
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    unsafe = evidence.model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(VirtualMultirunReadinessContractError, match="READINESS_UNSAFE"):
        assert_multirun_readiness_safe(unsafe)


def test_json_and_markdown_exports_are_secret_safe():
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    exported = export_multirun_readiness_json(evidence)
    markdown = render_multirun_readiness_markdown(evidence)
    text = json.dumps(exported).lower() + markdown.lower()
    assert exported["kis_virtual_multirun_readiness"]["virtual_execution_allowed"] is False
    assert "status: **virtual_execution_review_ready**" in markdown.lower()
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
