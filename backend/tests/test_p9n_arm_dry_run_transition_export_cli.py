from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager
from datetime import datetime

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_arm_dry_run_transition_export import (
    export_arm_dry_run_transition_apply_json,
    render_arm_dry_run_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
    export_new_rollout_start_authorization_json,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.run_factor_candidate_arm_dry_run_transition import run_cli
from backend.tests.p9n_fixtures import (
    P9N_NOW,
    activation_transition_count,
    authorized_arm_dry_run_apply_context,
)


pytestmark = pytest.mark.asyncio


def _args(**overrides) -> Namespace:
    base = dict(
        command="preflight",
        authorization_json=None,
        activation_journal_path=None,
        authorization_journal_path=None,
        source_gate_json=None,
        operator="alice",
        reason=None,
        apply_manifest_path=None,
        output_json=None,
        output_md=None,
        evidence_json=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9b_database, p9l_database, tmp_path):
    async with p9b_database["factory"]() as upstream:
        async with p9l_database["factory"]() as session:
            item = await authorized_arm_dry_run_apply_context(
                upstream, session, tmp_path
            )

    @asynccontextmanager
    async def _session():
        async with p9l_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_arm_dry_run_transition.get_db_session",
        _session,
    )

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return P9N_NOW if tz is None else P9N_NOW.astimezone(tz)

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_arm_dry_run_transition.datetime",
        _FrozenDatetime,
    )

    auth_path = tmp_path / "p9m-authorization.json"
    auth_path.write_text(
        json.dumps(export_new_rollout_start_authorization_json(item.authorization)),
        encoding="utf-8",
    )
    gate_path = tmp_path / "p8t-gate.json"
    gate_path.write_text(json.dumps(item.source_gate_document()), encoding="utf-8")
    return {
        "item": item,
        "auth_path": auth_path,
        "gate_path": gate_path,
        "args": _args(
            authorization_json=str(auth_path),
            activation_journal_path=str(item.activation_journal),
            authorization_journal_path=str(item.authorization_journal),
            source_gate_json=str(gate_path),
        ),
    }


async def test_cli_preflight_does_not_touch_the_journal(seeded, capsys):
    item = seeded["item"]
    before = activation_transition_count(item.activation_journal)
    code = await run_cli(seeded["args"])
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "preflight"
    assert output["blocked"] is False
    assert output["observed_pre_apply_state"] == "DISABLED"
    assert output["observed_pre_apply_output_mode"] == "NONE"
    assert output["transition_applied"] is False
    assert output["arm_dry_run_applied"] is False
    assert activation_transition_count(item.activation_journal) == before


async def test_cli_apply_advances_journal_and_writes_exports(
    seeded, tmp_path, capsys
):
    item = seeded["item"]
    before = activation_transition_count(item.activation_journal)
    out_json = tmp_path / "p9n.json"
    out_md = tmp_path / "p9n.md"
    manifest = tmp_path / "p9n.jsonl"
    args = seeded["args"]
    args.command = "apply"
    args.apply_manifest_path = str(manifest)
    args.output_json = str(out_json)
    args.output_md = str(out_md)
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())

    assert code == 0
    assert output["mode"] == "apply"
    assert output["status"] == "ARM_DRY_RUN_APPLIED"
    assert output["transition_applied"] is True
    assert output["arm_dry_run_applied"] is True
    assert output["dry_run_armed"] is True
    assert activation_transition_count(item.activation_journal) == before + 1
    state = replay_ranking_activation_journal(item.activation_journal)
    assert state.current_state.value == "DRY_RUN_ARMED"
    assert state.output_mode.value == "DRY_RUN"
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["arm_dry_run_applied"] is True
    assert exported["shadow_activated"] is False
    assert "DISABLED -> DRY_RUN_ARMED" in out_md.read_text(encoding="utf-8")


async def test_cli_apply_blocked_for_non_approver(seeded, capsys):
    item = seeded["item"]
    before = activation_transition_count(item.activation_journal)
    args = seeded["args"]
    args.command = "apply"
    args.operator = "mallory"
    code = await run_cli(args)
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 1
    assert output["status"] == "ARM_DRY_RUN_APPLY_BLOCKED"
    assert output["transition_applied"] is False
    assert activation_transition_count(item.activation_journal) == before


async def test_cli_export_command_is_secret_safe(seeded, tmp_path, capsys):
    args = seeded["args"]
    args.command = "apply"
    args.output_json = str(tmp_path / "apply.json")
    await run_cli(args)
    capsys.readouterr()

    export_json = tmp_path / "export.json"
    export_md = tmp_path / "export.md"
    code = await run_cli(
        _args(
            command="export",
            evidence_json=args.output_json,
            output_json=str(export_json),
            output_md=str(export_md),
        )
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["mode"] == "export"
    assert output["order_oms_kis_broker_calls"] == 0
    text = export_json.read_text(encoding="utf-8").lower()
    for secret in ("token", "secret", "account_number", "hashkey", "tr_id"):
        assert secret not in text
    assert "shadow activation" in export_md.read_text(encoding="utf-8").lower()


async def test_export_helpers_pin_no_submit(seeded, tmp_path, capsys):
    args = seeded["args"]
    args.command = "apply"
    args.output_json = str(tmp_path / "apply.json")
    await run_cli(args)
    capsys.readouterr()
    from pathlib import Path

    document = json.loads(Path(args.output_json).read_text(encoding="utf-8"))
    evidence = document["arm_dry_run_transition_apply"]
    exported = export_arm_dry_run_transition_apply_json(
        __import__(
            "backend.portfolio.factor_candidate_arm_dry_run_transition_models",
            fromlist=["ArmDryRunTransitionApplyEvidence"],
        ).ArmDryRunTransitionApplyEvidence.model_validate(evidence)
    )
    assert exported["order_oms_kis_broker_calls"] == 0
    assert callable(render_arm_dry_run_transition_apply_markdown)
