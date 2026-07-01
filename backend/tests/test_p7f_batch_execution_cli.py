from __future__ import annotations

import asyncio
import json

import backend.run_kis_virtual_batch_execution_plan as cli
from backend.tests.p7f_fixtures import ready_stored, review_only_stored


def _args(**kwargs):
    argv = []
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not None:
            argv.extend([flag, str(value)])
    return cli.build_parser().parse_args(argv)


def _write_stored(tmp_path, stored):
    path = tmp_path / "stored_batch.json"
    path.write_text(json.dumps(stored.model_dump(mode="json")), encoding="utf-8")
    return path


def _run(argv):
    return asyncio.run(cli.run_cli(argv))


def test_cli_ready_plan_exit_zero(tmp_path, capsys):
    stored = ready_stored()
    evidence = _write_stored(tmp_path, stored)
    code = _run(
        _args(
            batch_evidence_json=str(evidence),
            batch_id=stored.batch.batch_id,
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
            output_json=str(tmp_path / "out" / "plan.json"),
            output_md=str(tmp_path / "out" / "plan.md"),
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "PLAN_CREATED"
    assert payload["ordered_sides"] == ["SELL", "BUY"]
    assert payload["submitted"] is False
    assert payload["order_endpoint_called"] is False
    assert payload["cash_order_endpoint_called"] is False
    assert payload["oms_submit_attempted"] is False
    assert payload["kis_real_order_enabled"] is False
    assert (tmp_path / "out" / "manifest.jsonl").exists()
    assert (tmp_path / "out" / "plan.json").exists()
    assert (tmp_path / "out" / "plan.md").read_text(encoding="utf-8").startswith(
        "# KIS Virtual Batch Execution Plan"
    )


def test_cli_review_only_batch_exit_one(tmp_path, capsys):
    evidence = _write_stored(tmp_path, review_only_stored())
    code = _run(
        _args(
            batch_evidence_json=str(evidence),
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 1
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "NOT_ELIGIBLE"
    assert "REVIEW_ONLY" in payload["reason"]


def test_cli_best_effort_policy(tmp_path, capsys):
    evidence = _write_stored(tmp_path, ready_stored())
    code = _run(
        _args(
            batch_evidence_json=str(evidence),
            rollback_policy="best_effort",
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out.strip())["rollback_policy"] == "BEST_EFFORT"


def test_cli_missing_evidence_exit_three(tmp_path, capsys):
    code = _run(_args(manifest_path=str(tmp_path / "out" / "manifest.jsonl")))
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


def test_cli_batch_id_mismatch_exit_three(tmp_path, capsys):
    evidence = _write_stored(tmp_path, ready_stored())
    code = _run(
        _args(
            batch_evidence_json=str(evidence),
            batch_id="VOBT-" + "a" * 24,
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["reason"] == "BATCH_ID_MISMATCH"
