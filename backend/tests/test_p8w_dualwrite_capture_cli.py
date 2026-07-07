from __future__ import annotations

import argparse
import json

from backend.run_factor_candidate_dualwrite_capture import run_cli
from backend.tests.p8w_fixtures import (
    capture_policy,
    capture_rows,
    engine_legacy_scores,
    write_shadow_active_journal,
)


def _write(path, document) -> str:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _rows_doc():
    return {"rows": [row.model_dump(mode="json") for row in capture_rows()]}


def _policy_doc():
    return {"factor_scoring_policy": capture_policy().model_dump(mode="json")}


def _args(tmp_path, **overrides):
    ns = argparse.Namespace(
        journal_path=str(tmp_path / "journal.jsonl"),
        store_path=str(tmp_path / "store.jsonl"),
        as_of_date="2026-07-03",
        rows_json=_write(tmp_path / "rows.json", _rows_doc()),
        policy_json=_write(tmp_path / "policy.json", _policy_doc()),
        legacy_scores_json=None,
        expected_policy_fingerprint=None,
        comparison_policy_json=None,
        report_path=str(tmp_path / "reports.jsonl"),
        manifest_path=str(tmp_path / "captures.jsonl"),
        skip_compare=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def test_cli_capture_exits_zero(tmp_path, capsys):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    assert run_cli(_args(tmp_path)) == 0
    payload = json.loads(capsys.readouterr().out.strip())
    record = payload["p5c_dualwrite_capture"]
    assert record["legacy_capture_source"] == "P5C_COMPOSITE_PROXY"
    assert record["comparison_status"] == "SHADOW_COMPARED"
    assert payload["legacy_selection_authoritative"] is True
    store_lines = (tmp_path / "store.jsonl").read_text(encoding="utf-8").splitlines()
    assert len([line for line in store_lines if line.strip()]) == 2
    assert (tmp_path / "captures.jsonl").exists()


def test_cli_breach_exits_one(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    strict = _write(
        tmp_path / "strict.json",
        {"shadow_comparison_policy": {"max_rank_delta": "0"}},
    )
    scores = {
        symbol: str(score)
        for symbol, score in engine_legacy_scores(capture_rows()).items()
    }
    legacy = _write(tmp_path / "legacy.json", {"legacy_scores": scores})
    args = _args(
        tmp_path, comparison_policy_json=strict, legacy_scores_json=legacy
    )
    assert run_cli(args) == 1


def test_cli_without_shadow_active_exits_two(tmp_path):
    # no journal file -> replays to DISABLED
    assert run_cli(_args(tmp_path)) == 2


def test_cli_unsafe_rows_exits_four(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    document = _rows_doc()
    document["candidate_selection_replacement_allowed"] = True
    args = _args(tmp_path, rows_json=_write(tmp_path / "unsafe.json", document))
    assert run_cli(args) == 4


def test_cli_invalid_json_exits_three(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    bad = tmp_path / "bad.json"
    bad.write_text("[1]", encoding="utf-8")
    assert run_cli(_args(tmp_path, rows_json=str(bad))) == 3


def test_cli_expected_policy_fingerprint_mismatch_exits_one(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    assert run_cli(_args(tmp_path, expected_policy_fingerprint="0" * 64)) == 1


def test_cli_writes_outputs(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    out_json = tmp_path / "out" / "capture.json"
    out_md = tmp_path / "out" / "capture.md"
    args = _args(
        tmp_path,
        output_json=str(out_json),
        output_md=str(out_md),
        json=False,
        skip_compare=True,
    )
    assert run_cli(args) == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "p8w.v1"
    assert payload["p5c_dualwrite_capture"]["comparison_report_id"] is None
    assert "P8W P5C Dual-Write Capture" in out_md.read_text(encoding="utf-8")
