from __future__ import annotations

import pytest

import json
from argparse import Namespace

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_export import (
    export_request_rollback_authorization_json,
)
from backend.portfolio.run_factor_candidate_rollback_transition import run_cli
from backend.tests.p9a_fixtures import P9A_NOW, activation_transition_count, authorized_context



class _FrozenDatetime:
    """Freeze the CLI wall clock so a fixture-dated authorization stays inside its
    24h TTL regardless of the real date. The ACTIVE/EXPIRED split is covered by the
    applier unit tests, which pass an explicit ``now``."""

    @classmethod
    def now(cls, tz=None):
        return P9A_NOW if tz is None else P9A_NOW.astimezone(tz)


@pytest.fixture(autouse=True)
def _freeze_cli_clock(monkeypatch):
    import backend.portfolio.run_factor_candidate_rollback_transition as _climod
    monkeypatch.setattr(_climod, "datetime", _FrozenDatetime)

def _args(**overrides) -> Namespace:
    base = dict(
        authorization_json=None,
        activation_journal_path=None,
        authorization_journal_path=None,
        operator="alice",
        reason=None,
        apply_manifest_path=None,
        apply=False,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


def _context(tmp_path):
    ctx = authorized_context(tmp_path)
    auth_path = tmp_path / "authorization.json"
    auth_path.write_text(
        json.dumps(export_request_rollback_authorization_json(ctx.authorization)),
        encoding="utf-8",
    )
    return ctx, _args(
        authorization_json=str(auth_path),
        activation_journal_path=str(ctx.activation_journal),
        authorization_journal_path=str(ctx.authorization_journal),
    )


def test_cli_preflight_does_not_touch_the_journal(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    code = run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "preflight"
    assert output["blocked"] is False
    assert output["transition_applied"] is False
    assert output["observed_activation_state"] == "SHADOW_ACTIVE"
    assert activation_transition_count(ctx.activation_journal) == before


def test_cli_preflight_reports_blocked_for_non_approver(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    args.operator = "mallory"
    code = run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["blocked"] is True
    assert output["applier_is_approver"] is False
    assert "P9A_APPLIER_NOT_APPROVER" in output["reason_codes"]


def test_cli_apply_advances_the_journal(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    args.apply = True
    args.apply_manifest_path = str(tmp_path / "apply.jsonl")
    code = run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "apply"
    assert output["status"] == "ROLLBACK_REQUESTED_APPLIED"
    assert output["transition_applied"] is True
    assert output["rollback_executed"] is False
    assert output["resulting_activation_state"] == "ROLLBACK_REQUESTED"
    assert activation_transition_count(ctx.activation_journal) == before + 1
    assert replay_ranking_activation_journal(
        ctx.activation_journal
    ).current_state.value == "ROLLBACK_REQUESTED"


def test_cli_apply_blocked_is_non_zero_and_leaves_journal(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    args.apply = True
    args.operator = "mallory"
    code = run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["status"] == "APPLY_BLOCKED"
    assert output["transition_applied"] is False
    assert activation_transition_count(ctx.activation_journal) == before


def test_cli_apply_writes_exports(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    out_json = tmp_path / "apply.json"
    out_md = tmp_path / "apply.md"
    args.apply = True
    args.output_json = str(out_json)
    args.output_md = str(out_md)
    code = run_cli(args)
    capsys.readouterr()
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["rollback_executed"] is False
    assert exported["rollback_execution_blocked"] is True
    assert "no system rollback was" in out_md.read_text(encoding="utf-8")


def test_cli_rejects_unauthorized_document(tmp_path, capsys):
    ctx, args = _context(tmp_path)
    document = json.loads(
        (tmp_path / "authorization.json").read_text(encoding="utf-8")
    )
    document["request_rollback_authorization"]["status"] = "AUTHORIZATION_PENDING"
    (tmp_path / "authorization.json").write_text(json.dumps(document), encoding="utf-8")
    args.apply = True
    before = activation_transition_count(ctx.activation_journal)
    code = run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code in (3, 4)
    assert output["status"] == "ERROR"
    assert activation_transition_count(ctx.activation_journal) == before
