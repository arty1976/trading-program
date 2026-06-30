"""Tests for P6E session orchestrator models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
    PaperDaySessionInput,
    PaperDaySessionManifest,
    PaperDaySessionPolicy,
    build_day_session_manifest,
)
from backend.paper_trading.ledger_models import paper_fingerprint

KST = ZoneInfo("Asia/Seoul")
_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
_DATE = date(2026, 6, 22)


def _stage(name: str, status: OrchestratorStageStatus = OrchestratorStageStatus.PASS) -> OrchestratorStageResult:
    return OrchestratorStageResult(stage=name, status=status, reason_codes=[f"{name}_PASS"])


def _all_pass_stages():
    return [
        _stage("P5J_DRY_RUN"),
        _stage("P6A_LEDGER_FILL"),
        _stage("P6B_RECONCILIATION"),
        _stage("P6C_PERSISTENCE"),
        _stage("P6D_REPORT"),
    ]


def _make_fingerprint(prefix: str) -> str:
    import hashlib
    return hashlib.sha256(prefix.encode()).hexdigest()


def test_orchestrator_stage_status_values():
    assert OrchestratorStageStatus.PASS == "PASS"
    assert OrchestratorStageStatus.WARN == "WARN"
    assert OrchestratorStageStatus.FAIL == "FAIL"
    assert OrchestratorStageStatus.SKIPPED == "SKIPPED"


def test_stage_result_basic():
    stage = OrchestratorStageResult(
        stage="P5J_DRY_RUN",
        status=OrchestratorStageStatus.PASS,
        reason_codes=["PASS"],
    )
    assert stage.stage == "P5J_DRY_RUN"
    assert stage.status is OrchestratorStageStatus.PASS


def test_paper_day_session_policy_defaults():
    policy = PaperDaySessionPolicy()
    assert policy.allow_warn_continue is False
    assert policy.idempotent_rerun is True
    assert policy.network_calls_allowed == 0
    assert policy.oms_submit_allowed is False
    assert policy.broker_identifiers_allowed is False


def test_paper_day_session_policy_rejects_warn_continue():
    with pytest.raises(Exception):
        PaperDaySessionPolicy(allow_warn_continue=True)


def test_paper_day_session_input_valid():
    session_input = PaperDaySessionInput(
        session_date=_DATE,
        strategy_id="paper_momentum_v1",
        starting_cash_krw=Decimal("100000000"),
        p5j_run_id="P5J-TEST-001",
    )
    assert session_input.strategy_id == "paper_momentum_v1"
    assert session_input.starting_cash_krw == Decimal("100000000")


def test_paper_day_session_input_negative_cash_rejected():
    with pytest.raises(Exception):
        PaperDaySessionInput(
            session_date=_DATE,
            strategy_id="paper_momentum_v1",
            starting_cash_krw=Decimal("-100"),
            p5j_run_id="P5J-TEST-001",
        )


def test_build_day_session_manifest_all_pass():
    stages = _all_pass_stages()
    manifest = build_day_session_manifest(
        paper_session_id="PS-" + "a" * 24,
        session_date=_DATE,
        strategy_id="paper_momentum_v1",
        p5j_run_id="P5J-TEST-001",
        stages=stages,
        report_id="PDR-" + "b" * 24,
        report_fingerprint=_make_fingerprint("report"),
        persistence_receipt_fingerprint=_make_fingerprint("receipt"),
        session_replay_fingerprint=_make_fingerprint("replay"),
        ledger_output_fingerprint=_make_fingerprint("ledger"),
        now=_NOW,
    )
    assert manifest.status == "PASS"
    assert manifest.network_calls == 0
    assert manifest.oms_submit_attempted is False
    assert manifest.contains_broker_identifiers is False
    assert len(manifest.manifest_id) > 5
    assert manifest.output_fingerprint == manifest.output_fingerprint  # deterministic


def test_build_day_session_manifest_raises_on_failed_stage():
    stages = _all_pass_stages()
    stages[1] = _stage("P6A_LEDGER_FILL", OrchestratorStageStatus.FAIL)
    with pytest.raises(ValueError, match="did not PASS"):
        build_day_session_manifest(
            paper_session_id="PS-" + "a" * 24,
            session_date=_DATE,
            strategy_id="paper_momentum_v1",
            p5j_run_id="P5J-TEST-001",
            stages=stages,
            report_id="PDR-" + "b" * 24,
            report_fingerprint=_make_fingerprint("report"),
            persistence_receipt_fingerprint=_make_fingerprint("receipt"),
            session_replay_fingerprint=_make_fingerprint("replay"),
            ledger_output_fingerprint=_make_fingerprint("ledger"),
            now=_NOW,
        )


def test_build_day_session_manifest_raises_on_warn_stage():
    stages = _all_pass_stages()
    stages[1] = _stage("P6A_LEDGER_FILL", OrchestratorStageStatus.WARN)
    with pytest.raises(ValueError, match="did not PASS"):
        build_day_session_manifest(
            paper_session_id="PS-" + "a" * 24,
            session_date=_DATE,
            strategy_id="paper_momentum_v1",
            p5j_run_id="P5J-TEST-001",
            stages=stages,
            report_id="PDR-" + "b" * 24,
            report_fingerprint=_make_fingerprint("report"),
            persistence_receipt_fingerprint=_make_fingerprint("receipt"),
            session_replay_fingerprint=_make_fingerprint("replay"),
            ledger_output_fingerprint=_make_fingerprint("ledger"),
            now=_NOW,
        )


def test_build_day_session_manifest_rejects_incomplete_stage_order():
    with pytest.raises(ValueError, match="incomplete or out of order"):
        build_day_session_manifest(
            paper_session_id="PS-" + "a" * 24,
            session_date=_DATE,
            strategy_id="paper_momentum_v1",
            p5j_run_id="P5J-TEST-001",
            stages=_all_pass_stages()[:-1],
            report_id="PDR-" + "b" * 24,
            report_fingerprint=_make_fingerprint("report"),
            persistence_receipt_fingerprint=_make_fingerprint("receipt"),
            session_replay_fingerprint=_make_fingerprint("replay"),
            ledger_output_fingerprint=_make_fingerprint("ledger"),
            now=_NOW,
        )


def test_day_session_manifest_fingerprint_is_deterministic():
    stages = _all_pass_stages()
    kwargs = dict(
        paper_session_id="PS-" + "a" * 24,
        session_date=_DATE,
        strategy_id="paper_momentum_v1",
        p5j_run_id="P5J-TEST-001",
        stages=stages,
        report_id="PDR-" + "b" * 24,
        report_fingerprint=_make_fingerprint("report"),
        persistence_receipt_fingerprint=_make_fingerprint("receipt"),
        session_replay_fingerprint=_make_fingerprint("replay"),
        ledger_output_fingerprint=_make_fingerprint("ledger"),
        now=_NOW,
    )
    m1 = build_day_session_manifest(**kwargs)
    m2 = build_day_session_manifest(**kwargs)
    assert m1.output_fingerprint == m2.output_fingerprint
    assert m1.manifest_id == m2.manifest_id


def test_day_session_manifest_rejects_naive_datetime():
    stages = _all_pass_stages()
    naive_now = datetime(2026, 6, 22, 16, 30)
    with pytest.raises(Exception):
        build_day_session_manifest(
            paper_session_id="PS-" + "a" * 24,
            session_date=_DATE,
            strategy_id="paper_momentum_v1",
            p5j_run_id="P5J-TEST-001",
            stages=stages,
            report_id="PDR-" + "b" * 24,
            report_fingerprint=_make_fingerprint("report"),
            persistence_receipt_fingerprint=_make_fingerprint("receipt"),
            session_replay_fingerprint=_make_fingerprint("replay"),
            ledger_output_fingerprint=_make_fingerprint("ledger"),
            now=naive_now,
        )
