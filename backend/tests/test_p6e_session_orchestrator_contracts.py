"""Tests for P6E session orchestrator contracts."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.paper_trading.session_orchestrator_contracts import (
    PaperSessionOrchestratorContractError,
    assert_day_session_manifest_pass,
    validate_orchestrator_inputs,
)
from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
    build_day_session_manifest,
)

KST = ZoneInfo("Asia/Seoul")
_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
_DATE = date(2026, 6, 22)


def _fp(label: str) -> str:
    import hashlib
    return hashlib.sha256(label.encode()).hexdigest()


def _all_pass_stages():
    return [
        OrchestratorStageResult(stage=name, status=OrchestratorStageStatus.PASS, reason_codes=["OK"])
        for name in ["P5J_DRY_RUN", "P6A_LEDGER_FILL", "P6B_RECONCILIATION", "P6C_PERSISTENCE", "P6D_REPORT"]
    ]


def _valid_manifest():
    return build_day_session_manifest(
        paper_session_id="PS-" + "a" * 24,
        session_date=_DATE,
        strategy_id="paper_momentum_v1",
        p5j_run_id="P5J-TEST-001",
        stages=_all_pass_stages(),
        report_id="PDR-" + "b" * 24,
        report_fingerprint=_fp("report"),
        persistence_receipt_fingerprint=_fp("receipt"),
        session_replay_fingerprint=_fp("replay"),
        ledger_output_fingerprint=_fp("ledger"),
        now=_NOW,
    )


def test_assert_day_session_manifest_pass_accepts_valid():
    manifest = _valid_manifest()
    assert_day_session_manifest_pass(manifest)  # should not raise


def test_assert_day_session_manifest_pass_rejects_failed_stage():
    stages = _all_pass_stages()
    stages[2] = OrchestratorStageResult(
        stage="P6B_RECONCILIATION",
        status=OrchestratorStageStatus.FAIL,
        reason_codes=["FAIL"],
    )
    manifest = _valid_manifest()
    forged = manifest.model_construct(
        **{**manifest.__dict__, "stages": stages}
    )
    with pytest.raises(PaperSessionOrchestratorContractError, match="INVALID"):
        assert_day_session_manifest_pass(forged)


def test_assert_day_session_manifest_pass_rejects_skipped_stage():
    stages = _all_pass_stages()
    stages[3] = OrchestratorStageResult(
        stage="P6C_PERSISTENCE",
        status=OrchestratorStageStatus.SKIPPED,
        reason_codes=["UPSTREAM_FAILED"],
    )
    manifest = _valid_manifest()
    forged = manifest.model_construct(
        **{**manifest.__dict__, "stages": stages}
    )
    with pytest.raises(PaperSessionOrchestratorContractError, match="INVALID"):
        assert_day_session_manifest_pass(forged)


def test_validate_orchestrator_inputs_valid():
    validate_orchestrator_inputs(
        p5j_run_id="P5J-RUN-001",
        strategy_id="paper_v1",
        starting_cash_krw=100_000_000,
    )  # should not raise


def test_validate_orchestrator_inputs_empty_run_id():
    with pytest.raises(PaperSessionOrchestratorContractError, match="P5J_RUN_ID_EMPTY"):
        validate_orchestrator_inputs(
            p5j_run_id="  ",
            strategy_id="paper_v1",
            starting_cash_krw=100_000_000,
        )


def test_validate_orchestrator_inputs_empty_strategy_id():
    with pytest.raises(PaperSessionOrchestratorContractError, match="STRATEGY_ID_EMPTY"):
        validate_orchestrator_inputs(
            p5j_run_id="P5J-RUN-001",
            strategy_id="",
            starting_cash_krw=100_000_000,
        )


def test_validate_orchestrator_inputs_zero_cash():
    with pytest.raises(PaperSessionOrchestratorContractError, match="STARTING_CASH_NOT_POSITIVE"):
        validate_orchestrator_inputs(
            p5j_run_id="P5J-RUN-001",
            strategy_id="paper_v1",
            starting_cash_krw=0,
        )


def test_validate_orchestrator_inputs_negative_cash():
    with pytest.raises(PaperSessionOrchestratorContractError, match="STARTING_CASH_NOT_POSITIVE"):
        validate_orchestrator_inputs(
            p5j_run_id="P5J-RUN-001",
            strategy_id="paper_v1",
            starting_cash_krw=-1,
        )
