from __future__ import annotations

import argparse
import json

from backend.run_factor_candidate_shadow_dualwrite import run_cli
from backend.tests.p8v_fixtures import (
    BASE_SYMBOLS,
    DIVERGENT_SYMBOLS,
    NEAR_SYMBOLS,
    write_shadow_active_journal,
)


def _entries_doc(symbols, sectors=None):
    sectors = sectors or ["tech"] * len(symbols)
    return {
        "entries": [
            {
                "symbol": symbol,
                "rank": index + 1,
                "score": str(100 - index),
                "sector": sector,
            }
            for index, (symbol, sector) in enumerate(zip(symbols, sectors))
        ]
    }


def _write(path, document) -> str:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _record_args(tmp_path, side, as_of, entries_path, **overrides):
    ns = argparse.Namespace(
        command="record",
        journal_path=str(tmp_path / "journal.jsonl"),
        store_path=str(tmp_path / "store.jsonl"),
        side=side,
        as_of_date=as_of,
        entries_json=entries_path,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def _compare_args(tmp_path, as_of, **overrides):
    ns = argparse.Namespace(
        command="compare",
        journal_path=str(tmp_path / "journal.jsonl"),
        store_path=str(tmp_path / "store.jsonl"),
        as_of_date=as_of,
        policy_json=None,
        report_path=str(tmp_path / "reports.jsonl"),
        output_json=None,
        output_md=None,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def _seed_day(tmp_path, as_of, adopted_symbols, adopted_sectors=None):
    legacy = _write(tmp_path / f"legacy-{as_of}.json", _entries_doc(BASE_SYMBOLS))
    adopted = _write(
        tmp_path / f"adopted-{as_of}.json",
        _entries_doc(adopted_symbols, adopted_sectors),
    )
    assert run_cli(_record_args(tmp_path, "LEGACY", as_of, legacy)) == 0
    assert run_cli(_record_args(tmp_path, "ADOPTED_SHADOW", as_of, adopted)) == 0


def test_cli_record_and_compare_clean(tmp_path, capsys):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    _seed_day(tmp_path, "2026-07-06", NEAR_SYMBOLS)
    capsys.readouterr()
    assert run_cli(_compare_args(tmp_path, "2026-07-06")) == 0
    payload = json.loads(capsys.readouterr().out.strip())
    report = payload["shadow_daily_comparison_report"]
    assert report["status"] == "SHADOW_COMPARED"
    assert payload["candidate_selection_replacement_blocked"] is True


def test_cli_breach_exits_one_and_uses_previous_day(tmp_path, capsys):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    _seed_day(tmp_path, "2026-07-06", NEAR_SYMBOLS)
    _seed_day(
        tmp_path,
        "2026-07-07",
        DIVERGENT_SYMBOLS,
        ["fin"] * 7 + ["tech"] * 3,
    )
    assert run_cli(_compare_args(tmp_path, "2026-07-06")) == 0
    capsys.readouterr()
    assert run_cli(_compare_args(tmp_path, "2026-07-07")) == 1
    payload = json.loads(capsys.readouterr().out.strip())
    report = payload["shadow_daily_comparison_report"]
    assert report["status"] == "SHADOW_BREACH_CANDIDATE"
    assert report["previous_adopted_record_id"] is not None
    assert report["churn_ratio"] == "0.7000"


def test_cli_missing_record_exits_two(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    assert run_cli(_compare_args(tmp_path, "2026-07-06")) == 2


def test_cli_record_without_shadow_active_exits_two(tmp_path):
    # empty journal replays to DISABLED
    entries = _write(tmp_path / "legacy.json", _entries_doc(BASE_SYMBOLS))
    assert run_cli(_record_args(tmp_path, "LEGACY", "2026-07-06", entries)) == 2


def test_cli_unsafe_entries_document_exits_four(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    document = _entries_doc(BASE_SYMBOLS)
    document["candidate_selection_replacement_allowed"] = True
    unsafe = _write(tmp_path / "unsafe.json", document)
    assert run_cli(_record_args(tmp_path, "LEGACY", "2026-07-06", unsafe)) == 4


def test_cli_invalid_json_exits_three(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    bad = tmp_path / "bad.json"
    bad.write_text("[1,2]", encoding="utf-8")
    assert run_cli(_record_args(tmp_path, "LEGACY", "2026-07-06", str(bad))) == 3


def test_cli_compare_writes_outputs(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    _seed_day(tmp_path, "2026-07-06", NEAR_SYMBOLS)
    out_json = tmp_path / "out" / "report.json"
    out_md = tmp_path / "out" / "report.md"
    args = _compare_args(
        tmp_path,
        "2026-07-06",
        output_json=str(out_json),
        output_md=str(out_md),
        json=False,
    )
    assert run_cli(args) == 0
    assert json.loads(out_json.read_text(encoding="utf-8"))["schema_version"] == "p8v.v1"
    assert "SHADOW_COMPARED" in out_md.read_text(encoding="utf-8")
    reports = (tmp_path / "reports.jsonl").read_text(encoding="utf-8")
    assert len([line for line in reports.splitlines() if line.strip()]) == 1
