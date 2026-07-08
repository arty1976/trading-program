from __future__ import annotations

import argparse
import json

from backend.run_factor_candidate_daily_capture import run_cli
from backend.tests.p8v_fixtures import write_shadow_active_journal
from backend.tests.p8x_fixtures import (
    DAY_1,
    DAY_2,
    DAY_3,
    capture_policy,
    engine_scores,
    rows_for,
)


def _rows_json(as_of):
    return [row.model_dump(mode="json") for row in rows_for(as_of)]


def _plan_doc(days, *, with_requests=None):
    with_requests = days if with_requests is None else with_requests
    return {
        "expected_trading_days": [d.isoformat() for d in days],
        "requests": {
            d.isoformat(): {"rows": _rows_json(d)} for d in with_requests
        },
    }


def _write(path, document) -> str:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _args(tmp_path, command, plan_doc, **overrides):
    ns = argparse.Namespace(
        command=command,
        plan_json=_write(tmp_path / "plan.json", plan_doc),
        policy_json=_write(
            tmp_path / "policy.json",
            {"factor_scoring_policy": capture_policy().model_dump(mode="json")},
        ),
        journal_path=str(tmp_path / "journal.jsonl"),
        store_path=str(tmp_path / "store.jsonl"),
        capture_manifest_path=str(tmp_path / "captures.jsonl"),
        report_path=str(tmp_path / "reports.jsonl"),
        summary_manifest_path=str(tmp_path / "summaries.jsonl"),
        comparison_policy_json=None,
        expected_policy_fingerprint=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def test_cli_run_ok_exits_zero(tmp_path, capsys):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    assert run_cli(_args(tmp_path, "run", _plan_doc([DAY_1, DAY_2]))) == 0
    payload = json.loads(capsys.readouterr().out.strip())
    summary = payload["daily_capture_monitoring_summary"]
    assert summary["monitoring_status"] == "MONITORING_OK"
    assert summary["captured_count"] == 2
    assert payload["ranking_replacement_blocked"] is True


def test_cli_plan_exits_zero(tmp_path, capsys):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    assert run_cli(_args(tmp_path, "plan", _plan_doc([DAY_1, DAY_2]))) == 0
    summary = json.loads(capsys.readouterr().out.strip())[
        "daily_capture_monitoring_summary"
    ]
    assert summary["monitoring_status"] == "MONITORING_PLANNED"
    assert summary["planned_count"] == 2


def test_cli_attention_exits_one(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    # DAY_3 has no request -> MISSING -> ATTENTION
    plan = _plan_doc([DAY_1, DAY_2, DAY_3], with_requests=[DAY_1, DAY_2])
    assert run_cli(_args(tmp_path, "run", plan)) == 1


def test_cli_shadow_inactive_exits_one(tmp_path):
    # no journal file -> DISABLED -> all SHADOW_INACTIVE -> ATTENTION
    assert run_cli(_args(tmp_path, "run", _plan_doc([DAY_1]))) == 1


def test_cli_unsafe_plan_exits_four(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    doc = _plan_doc([DAY_1])
    doc["candidate_selection_replacement_allowed"] = True
    assert run_cli(_args(tmp_path, "run", doc)) == 4


def test_cli_invalid_json_exits_three(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    bad = tmp_path / "bad.json"
    bad.write_text("[1,2]", encoding="utf-8")
    args = _args(tmp_path, "run", _plan_doc([DAY_1]))
    args.plan_json = str(bad)
    assert run_cli(args) == 3


def test_cli_breach_exits_one(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    plan = {
        "expected_trading_days": [DAY_1.isoformat()],
        "requests": {
            DAY_1.isoformat(): {
                "rows": _rows_json(DAY_1),
                "legacy_scores": engine_scores(DAY_1),
            }
        },
    }
    strict = _write(
        tmp_path / "strict.json",
        {"shadow_comparison_policy": {"max_rank_delta": "0"}},
    )
    args = _args(tmp_path, "run", plan, comparison_policy_json=strict)
    assert run_cli(args) == 1


def test_cli_writes_outputs(tmp_path):
    write_shadow_active_journal(tmp_path / "journal.jsonl")
    out_json = tmp_path / "out" / "summary.json"
    out_md = tmp_path / "out" / "summary.md"
    args = _args(
        tmp_path,
        "run",
        _plan_doc([DAY_1, DAY_2]),
        output_json=str(out_json),
        output_md=str(out_md),
        json=False,
    )
    assert run_cli(args) == 0
    assert json.loads(out_json.read_text(encoding="utf-8"))["schema_version"] == "p8x.v1"
    assert "Operator Daily Capture Monitoring" in out_md.read_text(encoding="utf-8")
    summaries = (tmp_path / "summaries.jsonl").read_text(encoding="utf-8")
    assert len([line for line in summaries.splitlines() if line.strip()]) == 1
