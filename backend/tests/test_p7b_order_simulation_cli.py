from __future__ import annotations

import asyncio
import json

import backend.run_kis_virtual_order_simulation as cli
from backend.tests.p7b_fixtures import PAPER_SESSION_ID, blocked_decision, rejected_decision


def _args(**kwargs):
    argv = []
    for key, value in kwargs.items():
        flag = "--" + key.replace("_", "-")
        if value is True:
            argv.append(flag)
        elif value is not None:
            argv.extend([flag, str(value)])
    return cli.build_parser().parse_args(argv)


def _write_decision(tmp_path, decision):
    path = tmp_path / "decision.json"
    path.write_text(json.dumps(decision.model_dump(mode="json")), encoding="utf-8")
    return path


def _run(argv):
    return asyncio.run(cli.run_cli(argv))


def test_cli_completed_exit_zero(tmp_path, capsys):
    decision_path = _write_decision(tmp_path, blocked_decision())
    code = _run(
        _args(
            boundary_decision_json=str(decision_path),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode="full",
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
            output_json=str(tmp_path / "out" / "sim.json"),
            output_md=str(tmp_path / "out" / "sim.md"),
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["status"] == "COMPLETED"
    assert payload["order_status"] == "FILLED"
    assert payload["submitted"] is False
    assert payload["order_endpoint_called"] is False
    assert payload["cash_order_endpoint_called"] is False
    assert payload["oms_submit_attempted"] is False
    assert payload["kis_real_order_enabled"] is False
    assert (tmp_path / "out" / "manifest.jsonl").exists()
    assert (tmp_path / "out" / "sim.json").exists()
    assert (tmp_path / "out" / "sim.md").read_text(encoding="utf-8").startswith(
        "# KIS Virtual Order Simulation"
    )


def test_cli_rejected_decision_exit_one(tmp_path, capsys):
    decision_path = _write_decision(tmp_path, rejected_decision())
    code = _run(
        _args(
            boundary_decision_json=str(decision_path),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode="full",
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 1
    assert json.loads(capsys.readouterr().out.strip())["status"] == "REJECTED"


def test_cli_invalid_input_exit_three(tmp_path, capsys):
    code = _run(
        _args(
            boundary_decision_json=str(tmp_path / "missing.json"),
            paper_session_id=PAPER_SESSION_ID,
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


def test_cli_cancel_mode_completed(tmp_path, capsys):
    decision_path = _write_decision(tmp_path, blocked_decision())
    code = _run(
        _args(
            boundary_decision_json=str(decision_path),
            paper_session_id=PAPER_SESSION_ID,
            fill_mode="cancel",
            manifest_path=str(tmp_path / "out" / "manifest.jsonl"),
        )
    )
    assert code == 0
    payload = json.loads(capsys.readouterr().out.strip())
    assert payload["order_status"] == "CANCELLED"
    assert payload["filled_quantity"] == 0
