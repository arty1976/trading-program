"""Tests for P6E session orchestrator manifest writer."""

from __future__ import annotations

import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from backend.paper_trading.session_orchestrator_manifest import (
    PaperOrchestratorManifestError,
    build_orchestrator_manifest_entry,
    write_orchestrator_manifest,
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


def test_build_orchestrator_manifest_entry_fields():
    manifest = _valid_manifest()
    entry = build_orchestrator_manifest_entry(manifest=manifest, now=_NOW)
    assert entry["network_calls"] == 0
    assert entry["oms_submit_attempted"] is False
    assert entry["contains_broker_identifiers"] is False
    assert entry["status"] == "PASS"
    assert "manifest_id" in entry
    assert "paper_session_id" in entry
    assert "output_fingerprint" in entry


def test_build_orchestrator_manifest_entry_no_broker_fields():
    manifest = _valid_manifest()
    entry = build_orchestrator_manifest_entry(manifest=manifest, now=_NOW)
    blocked = {"broker_order_id", "account_no", "hashkey", "tr_id", "raw_payload"}
    assert not blocked & set(entry.keys())


def test_write_orchestrator_manifest_creates_valid_jsonl(tmp_path):
    manifest = _valid_manifest()
    path = tmp_path / "test_orchestrator_manifest.jsonl"
    result_path = write_orchestrator_manifest(path, manifest, now=_NOW)
    assert result_path.exists()
    lines = result_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert data["status"] == "PASS"
    assert data["network_calls"] == 0


def test_write_orchestrator_manifest_appends(tmp_path):
    manifest = _valid_manifest()
    path = tmp_path / "orchestrator_manifest.jsonl"
    write_orchestrator_manifest(path, manifest, now=_NOW)
    write_orchestrator_manifest(path, manifest, now=_NOW)
    lines = path.read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 2


def test_write_orchestrator_manifest_creates_parent_dirs(tmp_path):
    manifest = _valid_manifest()
    path = tmp_path / "nested" / "deep" / "orchestrator_manifest.jsonl"
    write_orchestrator_manifest(path, manifest, now=_NOW)
    assert path.exists()


def test_manifest_writer_rejects_naive_recorded_at(tmp_path):
    with pytest.raises(PaperOrchestratorManifestError, match="TIME_NOT_TIMEZONE_AWARE"):
        write_orchestrator_manifest(
            tmp_path / "manifest.jsonl",
            _valid_manifest(),
            now=_NOW.replace(tzinfo=None),
        )
