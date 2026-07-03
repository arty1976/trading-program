from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_engine_validation_contracts import (
    FactorEngineValidationContractError,
    assert_factor_validation_safe,
    assert_validation_evidence_safe,
    export_factor_validation_json,
    render_factor_validation_markdown,
)
from backend.portfolio.factor_engine_validation_runner import (
    run_factor_engine_validation,
)
from backend.tests.p8m_fixtures import P8M_NOW, factor_rows, hook_config


async def _legacy_evidence():
    return await run_factor_engine_validation(
        hook_config(), factor_rows(8), now=P8M_NOW
    )


@pytest.mark.asyncio
async def test_export_json_and_markdown_are_secret_safe():
    evidence = await _legacy_evidence()
    payload = export_factor_validation_json(evidence)
    rendered = json.dumps(payload).lower()
    markdown = render_factor_validation_markdown(evidence)
    for forbidden in ("broker_order_id", "account_no", "raw_payload", '"tr_id"', '"hashkey"'):
        assert forbidden not in rendered
    assert "grants no order permission" in markdown.lower()
    assert "legacy-compatible proxy" in markdown.lower()


@pytest.mark.asyncio
async def test_true_only_flags_are_rejected():
    evidence = await _legacy_evidence()
    for field in ("order_submission_allowed", "submitted", "oms_submit_attempted"):
        tampered = evidence.model_copy(update={field: True})
        with pytest.raises(FactorEngineValidationContractError):
            assert_validation_evidence_safe(tampered)


@pytest.mark.asyncio
async def test_fingerprint_tamper_is_rejected():
    evidence = await _legacy_evidence()
    tampered = evidence.model_copy(update={"output_fingerprint": "f" * 64})
    with pytest.raises(FactorEngineValidationContractError):
        assert_validation_evidence_safe(tampered)


def test_unsafe_payload_scanner_rejects_forbidden_keys():
    with pytest.raises(FactorEngineValidationContractError, match="UNSAFE"):
        assert_factor_validation_safe({"broker_order_id": "X1"})
    with pytest.raises(FactorEngineValidationContractError, match="UNSAFE"):
        assert_factor_validation_safe({"nested": {"api_key": "leak"}})
