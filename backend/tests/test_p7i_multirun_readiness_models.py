from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
    MultirunReadinessPolicy,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
)
from backend.tests.p7i_fixtures import P7I_NOW, readiness_input, ready_inputs


def test_default_policy_requires_three_runs():
    policy = MultirunReadinessPolicy()
    assert policy.min_ready_runs == 3
    assert policy.max_single_run_loss_krw > 0


def test_safe_input_contains_p7h_promotion_and_metrics():
    value = readiness_input(0)
    assert value.promotion.status.value == "READY"
    assert value.gross_notional_krw > 0
    assert value.input_fingerprint


def test_input_forbids_secret_fields():
    payload = readiness_input(0).model_dump(mode="python")
    payload["token"] = "not-allowed"
    with pytest.raises(ValidationError):
        PaperRunReadinessInput.model_validate(payload)


def test_ready_evidence_is_review_only_not_execution_permission():
    evidence = build_multirun_readiness(ready_inputs(), now=P7I_NOW)
    assert evidence.status is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
    assert evidence.virtual_execution_allowed is False
    assert evidence.submitted is False
    assert evidence.oms_submit_attempted is False


def test_evidence_forbids_raw_payload_field():
    payload = build_multirun_readiness(ready_inputs(), now=P7I_NOW).model_dump(
        mode="python"
    )
    payload["raw_payload"] = {}
    with pytest.raises(ValidationError):
        KisVirtualMultirunReadinessEvidence.model_validate(payload)
