from __future__ import annotations

import json
from datetime import date

from backend.paper_trading.replay_batch_manifest import write_replay_batch_manifest
from backend.run_paper_promotion_evidence import build_parser, run_cli
from backend.tests.p6f_fixtures import build_batch, fail_day, no_trade_day, pass_day


def _write_pass_batch(tmp_path):
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    manifest = tmp_path / "replay_batch_manifest.jsonl"
    write_replay_batch_manifest(manifest, batch)
    return batch, manifest


def _run(argv):
    return run_cli(build_parser().parse_args(argv))


def test_cli_ready_exit_zero(tmp_path, capsys):
    _, manifest = _write_pass_batch(tmp_path)
    code = _run(
        [
            "--batch-manifest",
            str(manifest),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--markdown-out",
            str(tmp_path / "out" / "evidence.md"),
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "READY"
    assert payload["kis_virtual_allowed"] is True
    assert payload["next_step"] == "KIS_VIRTUAL_PROVISIONING_REVIEW"
    assert payload["network_calls"] == 0
    assert payload["oms_submit_attempted"] is False
    assert payload["kis_virtual_call_attempted"] is False
    assert payload["live_auto_enabled"] is False
    assert payload["kis_real_order_enabled"] is False
    assert (tmp_path / "out" / "promotion_evidence_manifest.jsonl").exists()
    markdown = (tmp_path / "out" / "evidence.md").read_text(encoding="utf-8")
    assert "# Paper Promotion Evidence Pack" in markdown


def test_cli_review_warning_exit_two(tmp_path, capsys):
    _, manifest = _write_pass_batch(tmp_path)
    code = _run(
        [
            "--batch-manifest",
            str(manifest),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--review-warning",
            "manual_check",
        ]
    )
    assert code == 2
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "REVIEW_REQUIRED"
    assert payload["kis_virtual_allowed"] is False


def test_cli_blocking_warning_exit_one(tmp_path, capsys):
    _, manifest = _write_pass_batch(tmp_path)
    code = _run(
        [
            "--batch-manifest",
            str(manifest),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--blocking-warning",
            "risk_breach",
        ]
    )
    assert code == 1
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "BLOCKED"
    assert payload["kis_virtual_allowed"] is False


def test_cli_rejects_manifest_without_pass_batch(tmp_path, capsys):
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            fail_day(date(2026, 6, 23)),
        ]
    )
    manifest = tmp_path / "replay_batch_manifest.jsonl"
    write_replay_batch_manifest(manifest, batch)
    code = _run(["--batch-manifest", str(manifest), "--manifest-dir", str(tmp_path / "out")])
    assert code == 3
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "ERROR"
    assert "NO_PASS_BATCH_FOUND" in payload["reason"]


def test_cli_missing_manifest_is_fail_closed(tmp_path, capsys):
    code = _run(
        ["--batch-manifest", str(tmp_path / "missing.jsonl"), "--manifest-dir", str(tmp_path / "out")]
    )
    assert code == 3
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "ERROR"


def test_cli_selects_batch_by_id(tmp_path, capsys):
    batch, manifest = _write_pass_batch(tmp_path)
    code = _run(
        [
            "--batch-manifest",
            str(manifest),
            "--manifest-dir",
            str(tmp_path / "out"),
            "--batch-id",
            batch.batch_id,
        ]
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["batch_id"] == batch.batch_id
