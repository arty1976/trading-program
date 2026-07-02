from __future__ import annotations

import json
from datetime import timedelta

import backend.run_kis_virtual_exit_policy as cli
from backend.tests.p8g_fixtures import (
    P8G_NOW,
    active_parent_export,
    complete_exit_policy,
    evaluation_context,
    position_snapshot,
)


def _args(*items: str):
    return cli.build_parser().parse_args(list(items))


def _write(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _paths(tmp_path, *, policy=None, positions=None, context=None):
    parent = tmp_path / "parent.json"
    exit_policy = tmp_path / "exit-policy.json"
    position_file = tmp_path / "positions.json"
    context_file = tmp_path / "context.json"
    _write(parent, active_parent_export())
    _write(
        exit_policy,
        (policy or complete_exit_policy()).model_dump(mode="json"),
    )
    _write(
        position_file,
        {
            "positions": [
                item.model_dump(mode="json")
                for item in (positions or [position_snapshot()])
            ]
        },
    )
    _write(context_file, (context or evaluation_context()).model_dump(mode="json"))
    return parent, exit_policy, position_file, context_file


def _run(tmp_path, *, policy=None, positions=None, context=None, outputs=False):
    parent, exit_policy, position_file, context_file = _paths(
        tmp_path, policy=policy, positions=positions, context=context
    )
    args = [
        "--policy-json", str(parent),
        "--exit-policy-json", str(exit_policy),
        "--positions-json", str(position_file),
        "--context-json", str(context_file),
        "--manifest-path", str(tmp_path / "manifest.jsonl"),
        "--json",
    ]
    if outputs:
        args.extend(
            [
                "--output-json", str(tmp_path / "output.json"),
                "--output-md", str(tmp_path / "output.md"),
            ]
        )
    return cli.run_cli(_args(*args))


def test_cli_hold_exit_codes_and_exports(tmp_path, capsys):
    code = _run(tmp_path, outputs=True)
    result = json.loads(capsys.readouterr().out)
    assert code == 0
    assert result["status"] == "HOLD"
    assert (tmp_path / "output.json").exists()
    assert (tmp_path / "output.md").exists()


def test_cli_exit_triggered_returns_one(tmp_path, capsys):
    code = _run(
        tmp_path,
        context=evaluation_context(kill_switch_active=True),
    )
    result = json.loads(capsys.readouterr().out)
    assert code == 1
    assert result["status"] == "EXIT_TRIGGERED"
    assert result["primary_triggers"] == ["EXIT_KILL_SWITCH"]


def test_cli_not_ready_returns_two(tmp_path, capsys):
    code = _run(tmp_path, policy=complete_exit_policy(stop_loss_pct=None))
    assert code == 2
    assert json.loads(capsys.readouterr().out)["status"] == "NOT_READY"


def test_cli_stale_quote_fail_returns_three(tmp_path, capsys):
    code = _run(
        tmp_path,
        positions=[
            position_snapshot(quote_timestamp=P8G_NOW - timedelta(seconds=2))
        ],
        context=evaluation_context(now=P8G_NOW),
        policy=complete_exit_policy(stale_quote_max_seconds=1),
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_cli_unsafe_input_returns_four(tmp_path, capsys):
    parent, exit_policy, positions, context = _paths(tmp_path)
    document = json.loads(parent.read_text(encoding="utf-8"))
    document["raw_payload"] = {"api_token": "unsafe"}
    _write(parent, document)
    code = cli.run_cli(
        _args(
            "--policy-json", str(parent),
            "--exit-policy-json", str(exit_policy),
            "--positions-json", str(positions),
            "--context-json", str(context),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_invalid_json_returns_three(tmp_path, capsys):
    parent, exit_policy, positions, context = _paths(tmp_path)
    exit_policy.write_text("not-json", encoding="utf-8")
    code = cli.run_cli(
        _args(
            "--policy-json", str(parent),
            "--exit-policy-json", str(exit_policy),
            "--positions-json", str(positions),
            "--context-json", str(context),
            "--manifest-path", str(tmp_path / "manifest.jsonl"),
        )
    )
    assert code == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
