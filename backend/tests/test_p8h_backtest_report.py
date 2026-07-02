from __future__ import annotations

import json

import pytest

from backend.backtest.manifest import BacktestManifestError, write_backtest_manifest
from backend.backtest.report import export_backtest_json, render_backtest_markdown
from backend.tests.p8h_fixtures import run


def test_markdown_contains_required_tables():
    markdown = render_backtest_markdown(run())
    assert "## Performance metrics" in markdown
    assert "## Monthly returns" in markdown
    assert "## Top trades" in markdown
    assert "## Exit reason distribution" in markdown


def test_json_export_is_secret_safe_and_no_submit():
    document = export_backtest_json(run())
    text = json.dumps(document).lower()
    assert '"network_calls": 0' in text
    assert '"submitted": false' in text
    assert "broker_order_id" not in text
    assert "account_no" not in text


def test_manifest_append_is_idempotent(tmp_path):
    target = tmp_path / "backtests.jsonl"
    result = run()
    write_backtest_manifest(target, result)
    write_backtest_manifest(target, result)
    assert len(target.read_text(encoding="utf-8").splitlines()) == 1


def test_manifest_same_id_different_fingerprint_conflicts(tmp_path):
    target = tmp_path / "backtests.jsonl"
    write_backtest_manifest(target, run())
    with pytest.raises(BacktestManifestError, match="CONFLICT"):
        write_backtest_manifest(target, run(commission_bps="10"))


def test_crash_report_attributes_exit_reason():
    markdown = render_backtest_markdown(run("config_crash.json"))
    assert "EXIT_STOP_LOSS" in markdown
