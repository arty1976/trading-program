from __future__ import annotations

import argparse
import copy
import json

from backend.run_factor_candidate_ranking_activation import run_cli
from backend.tests.p8u_fixtures import ready_gate_document


def _write(path, document) -> str:
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    return str(path)


def _transition_args(tmp_path, action, **overrides):
    ns = argparse.Namespace(
        command="transition",
        journal_path=str(tmp_path / "journal.jsonl"),
        action=action,
        operator_name="primary-op",
        operator_reason="cli test",
        co_operator_name=None,
        co_operator_reason=None,
        p8t_gate_json=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    for key, value in overrides.items():
        setattr(ns, key, value)
    return ns


def _status_args(tmp_path):
    return argparse.Namespace(
        command="status", journal_path=str(tmp_path / "journal.jsonl"), json=True
    )


def _gate_path(tmp_path):
    return _write(tmp_path / "gate.json", ready_gate_document())


def test_cli_full_lifecycle_and_status(tmp_path, capsys):
    gate = _gate_path(tmp_path)
    steps = [
        ("ARM_DRY_RUN", {"p8t_gate_json": gate}),
        (
            "ACTIVATE_SHADOW",
            {
                "p8t_gate_json": gate,
                "co_operator_name": "risk-op",
                "co_operator_reason": "co-sign",
            },
        ),
        ("REQUEST_ROLLBACK", {}),
        ("CONFIRM_ROLLBACK", {}),
        ("RESET", {}),
    ]
    for action, overrides in steps:
        assert run_cli(_transition_args(tmp_path, action, **overrides)) == 0, action
    capsys.readouterr()
    assert run_cli(_status_args(tmp_path)) == 0
    state = json.loads(capsys.readouterr().out.strip())
    record = state["ranking_rollout_activation_state"]
    assert record["current_state"] == "DISABLED"
    assert record["transition_count"] == 5
    assert state["candidate_selection_replacement_blocked"] is True


def test_cli_status_on_missing_journal_is_disabled(tmp_path, capsys):
    assert run_cli(_status_args(tmp_path)) == 0
    state = json.loads(capsys.readouterr().out.strip())
    assert state["ranking_rollout_activation_state"]["current_state"] == "DISABLED"


def test_cli_invalid_transition_exits_one(tmp_path, capsys):
    gate = _gate_path(tmp_path)
    args = _transition_args(
        tmp_path,
        "ACTIVATE_SHADOW",
        p8t_gate_json=gate,
        co_operator_name="risk-op",
    )
    assert run_cli(args) == 1
    assert json.loads(capsys.readouterr().out.strip())["status"] == "ERROR"


def test_cli_missing_gate_exits_two(tmp_path):
    assert run_cli(_transition_args(tmp_path, "ARM_DRY_RUN")) == 2


def test_cli_missing_co_operator_exits_two(tmp_path):
    gate = _gate_path(tmp_path)
    assert run_cli(_transition_args(tmp_path, "ARM_DRY_RUN", p8t_gate_json=gate)) == 0
    assert (
        run_cli(_transition_args(tmp_path, "ACTIVATE_SHADOW", p8t_gate_json=gate)) == 2
    )


def test_cli_unsafe_gate_document_exits_four(tmp_path):
    document = copy.deepcopy(ready_gate_document())
    document["candidate_selection_replacement_allowed"] = True
    unsafe = _write(tmp_path / "unsafe.json", document)
    assert run_cli(_transition_args(tmp_path, "ARM_DRY_RUN", p8t_gate_json=unsafe)) == 4


def test_cli_invalid_gate_json_exits_three(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("[1, 2, 3]", encoding="utf-8")
    assert (
        run_cli(_transition_args(tmp_path, "ARM_DRY_RUN", p8t_gate_json=str(bad))) == 3
    )


def test_cli_writes_outputs(tmp_path):
    gate = _gate_path(tmp_path)
    out_json = tmp_path / "out" / "transition.json"
    out_md = tmp_path / "out" / "transition.md"
    args = _transition_args(
        tmp_path,
        "ARM_DRY_RUN",
        p8t_gate_json=gate,
        output_json=str(out_json),
        output_md=str(out_md),
        json=False,
    )
    assert run_cli(args) == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "p8u.v1"
    assert (
        payload["ranking_rollout_activation_transition"]["to_state"] == "DRY_RUN_ARMED"
    )
    assert "ARM_DRY_RUN" in out_md.read_text(encoding="utf-8")
