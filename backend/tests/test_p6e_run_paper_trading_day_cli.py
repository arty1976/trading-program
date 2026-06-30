"""Tests for P6E run_paper_trading_day CLI."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageResult,
    OrchestratorStageStatus,
)


def _make_valid_manifest():
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import hashlib

    KST = ZoneInfo("Asia/Seoul")
    now = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
    session_date = date(2026, 6, 22)

    def fp(label):
        return hashlib.sha256(label.encode()).hexdigest()

    from backend.paper_trading.session_orchestrator_models import build_day_session_manifest

    stages = [
        OrchestratorStageResult(stage=n, status=OrchestratorStageStatus.PASS, reason_codes=["OK"])
        for n in ["P5J_DRY_RUN", "P6A_LEDGER_FILL", "P6B_RECONCILIATION", "P6C_PERSISTENCE", "P6D_REPORT"]
    ]
    return build_day_session_manifest(
        paper_session_id="PS-" + "a" * 24,
        session_date=session_date,
        strategy_id="paper_momentum_v1",
        p5j_run_id="P5J-TEST-001",
        stages=stages,
        report_id="PDR-" + "b" * 24,
        report_fingerprint=fp("report"),
        persistence_receipt_fingerprint=fp("receipt"),
        session_replay_fingerprint=fp("replay"),
        ledger_output_fingerprint=fp("ledger"),
        now=now,
    )


def test_cli_help_exits_zero():
    """CLI --help should print usage and exit 0."""
    with pytest.raises(SystemExit) as exc_info:
        with patch("sys.argv", ["run_paper_trading_day.py", "--help"]):
            import importlib
            import backend.run_paper_trading_day as cli_mod
            importlib.reload(cli_mod)
            cli_mod.main()
    # argparse exits 0 for --help
    assert exc_info.value.code == 0


def test_cli_missing_required_args_exits_nonzero():
    """CLI without --date or --p5j-run-id should exit with error code."""
    with pytest.raises(SystemExit) as exc_info:
        with patch("sys.argv", ["run_paper_trading_day.py"]):
            import importlib
            import backend.run_paper_trading_day as cli_mod
            importlib.reload(cli_mod)
            cli_mod.main()
    assert exc_info.value.code != 0


def test_build_fixture_p5j_manifest_is_pass():
    """The fixture p5j manifest used by the CLI should be in PASS state."""
    from backend.run_paper_trading_day import _build_p5j_manifest_and_intents
    from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready

    manifest, intents = _build_p5j_manifest_and_intents("AUTO")
    assert_paper_e2e_ready(manifest)
    assert sum(manifest.safety.external_network_calls.values()) == 0
    assert manifest.safety.oms_submit_attempted is False
    assert len(intents) >= 1


def test_build_fixture_p5j_manifest_rejects_run_id_mismatch():
    from backend.run_paper_trading_day import _build_p5j_manifest_and_intents

    with pytest.raises(ValueError, match="P5J_RUN_ID_MISMATCH"):
        _build_p5j_manifest_and_intents("P5J-NOT-THE-GENERATED-ID")


def test_build_fixture_market_snapshots_returns_list():
    from datetime import date, datetime
    from zoneinfo import ZoneInfo
    from backend.run_paper_trading_day import _build_fixture_market_snapshots

    KST = ZoneInfo("Asia/Seoul")
    now = datetime(2026, 6, 22, 16, 30, tzinfo=KST)
    snapshots = _build_fixture_market_snapshots(date(2026, 6, 22), now)
    assert len(snapshots) >= 1
    for snap in snapshots:
        assert snap.network_calls == 0
        assert snap.reference_price_krw > 0


def test_build_fixture_order_intents_returns_list():
    from backend.run_paper_trading_day import _build_p5j_manifest_and_intents

    _, intents = _build_p5j_manifest_and_intents("AUTO")
    assert len(intents) >= 1
    for intent in intents:
        assert "symbol" in intent
        assert "preflight" in intent


def test_fixture_order_intents_no_broker_identifiers():
    from backend.run_paper_trading_day import _build_p5j_manifest_and_intents
    _, intents = _build_p5j_manifest_and_intents("AUTO")
    blocked = {"broker_order_id", "account_no", "hashkey", "tr_id"}
    for intent in intents:
        assert not blocked & set(intent.keys())


@pytest.mark.asyncio
async def test_run_session_invalid_date_returns_input_error(tmp_path):
    from backend.run_paper_trading_day import _run_session

    args = argparse.Namespace(
        date="not-a-date",
        strategy_id="paper-e2e-v1",
        starting_cash=100_000_000,
        p5j_run_id="AUTO",
        manifest_dir=str(tmp_path),
    )
    assert await _run_session(args) == 2
