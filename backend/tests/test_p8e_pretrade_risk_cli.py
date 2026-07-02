from __future__ import annotations

import json

import pytest

import backend.run_kis_virtual_pretrade_risk as cli
from backend.tests.p8e_fixtures import (
    active_policy_export_document,
    candidate_draft,
    passing_context,
)


def _write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def _args(tmp_path, *, policy=None, candidate=None, context=None):
    policy = policy if policy is not None else active_policy_export_document()
    candidate = (
        candidate if candidate is not None else candidate_draft().model_dump(mode="json")
    )
    context = (
        context if context is not None else passing_context().model_dump(mode="json")
    )
    return cli.build_parser().parse_args(
        [
            "--policy-json",
            str(_write(tmp_path / "policy.json", policy)),
            "--candidate-json",
            str(_write(tmp_path / "candidate.json", candidate)),
            "--context-json",
            str(_write(tmp_path / "context.json", context)),
            "--manifest-path",
            str(tmp_path / "manifest.jsonl"),
        ]
    )


def test_cli_pass_exit_zero(tmp_path, capsys):
    assert cli.run_cli(_args(tmp_path)) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "RISK_PASS"
    assert payload["order_submission_allowed"] is False


def test_cli_reject_exit_one(tmp_path, capsys):
    context = passing_context(trading_halt_flag=True).model_dump(mode="json")
    assert cli.run_cli(_args(tmp_path, context=context)) == 1
    assert json.loads(capsys.readouterr().out)["status"] == "RISK_REJECT"


def test_cli_missing_context_fail_exit_three(tmp_path, capsys):
    context = passing_context(quote_price_krw=None).model_dump(mode="json")
    assert cli.run_cli(_args(tmp_path, context=context)) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "FAIL"


def test_cli_unsafe_candidate_exit_four(tmp_path, capsys):
    candidate = candidate_draft().model_dump(mode="json")
    candidate["broker_order_id"] = "X123"
    assert cli.run_cli(_args(tmp_path, candidate=candidate)) == 4
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"


def test_cli_invalid_input_exit_three(tmp_path, capsys):
    candidate = candidate_draft().model_dump(mode="json")
    candidate["quantity"] = -5
    assert cli.run_cli(_args(tmp_path, candidate=candidate)) == 3
    assert json.loads(capsys.readouterr().out)["status"] == "ERROR"
