from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.trading.paper_e2e_models import (
    ALL_STAGE_ORDER,
    EXECUTED_STAGE_ORDER,
    PaperE2ERunRequest,
    PaperE2ESafetyEvidence,
    PaperE2EStatus,
    PaperE2EStepEvidence,
    PaperE2EStepName,
    PaperE2EStepStatus,
)
from backend.trading.paper_e2e_runner import run_paper_e2e_dry_run


def test_default_models_encode_closed_runtime_boundaries():
    request = PaperE2ERunRequest()
    safety = PaperE2ESafetyEvidence()

    assert request.trading_mode == "dry_run"
    assert request.bid_ask_spread_pct == Decimal("0.001")
    assert safety.live_auto_enabled is False
    assert safety.kis_real_order_enabled is False
    assert safety.approval_gate_called is False
    assert safety.oms_submit_attempted is False
    assert safety.order_fields_redacted is True
    assert all(count == 0 for count in safety.external_network_calls.values())


def test_models_reject_open_live_or_execution_boundaries():
    with pytest.raises(ValidationError):
        PaperE2ERunRequest(trading_mode="live_auto")
    with pytest.raises(ValidationError):
        PaperE2ESafetyEvidence(live_auto_enabled=True)
    with pytest.raises(ValidationError):
        PaperE2ESafetyEvidence(kis_real_order_enabled=True)
    with pytest.raises(ValidationError):
        PaperE2ESafetyEvidence(oms_submit_attempted=True)


def test_unexecuted_stage_must_be_explicitly_blocked():
    with pytest.raises(ValidationError, match="must be BLOCKED"):
        PaperE2EStepEvidence(
            stage=PaperE2EStepName.UNIVERSE,
            status=PaperE2EStepStatus.FAIL,
            executed=False,
        )


def test_pass_manifest_contains_nine_executed_and_two_blocked_boundaries():
    result = run_paper_e2e_dry_run()

    assert result.manifest.status is PaperE2EStatus.PASS
    assert [step.stage for step in result.manifest.steps] == list(ALL_STAGE_ORDER)
    assert [link.stage for link in result.manifest.lineage.links] == list(
        EXECUTED_STAGE_ORDER
    )
    assert all(
        step.status is PaperE2EStepStatus.PASS
        for step in result.manifest.steps[: len(EXECUTED_STAGE_ORDER)]
    )
    assert all(
        step.status is PaperE2EStepStatus.BLOCKED and not step.executed
        for step in result.manifest.steps[len(EXECUTED_STAGE_ORDER) :]
    )


def test_redacted_preflight_schema_cannot_accept_executable_fields():
    payload = run_paper_e2e_dry_run().redacted_preflight.model_dump(mode="json")
    payload["order_price"] = 71000
    with pytest.raises(ValidationError):
        type(run_paper_e2e_dry_run().redacted_preflight).model_validate(payload)
