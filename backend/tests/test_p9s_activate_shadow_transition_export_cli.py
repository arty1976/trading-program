from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_activate_shadow_transition_export import (
    export_activate_shadow_transition_apply_json,
    render_activate_shadow_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.run_factor_candidate_activate_shadow_transition import (
    build_parser,
    run_cli,
)
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    DESIGNATED_OPERATOR,
    OPERATOR_DISPLAY_NAME,
    OTHER_OPERATOR,
    P9S_NOW,
    authorization_document,
    authorized_context_p9s,
    source_gate_document,
)


pytestmark = pytest.mark.asyncio

SECRET_MARKERS = (
    "app_secret",
    "app_key",
    "token",
    "password",
    "account_no",
    "hashkey",
    "tr_id",
    "broker_order_id",
)


async def _apply(session, ctx, *, principal=DESIGNATED_OPERATOR):
    return await apply_activate_shadow_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        source_gate=ctx.source_gate,
        apply_operator_principal_id=principal,
        apply_operator_display_name=OPERATOR_DISPLAY_NAME,
        reason=APPLY_REASON,
        now=P9S_NOW,
        apply_manifest_path=ctx.apply_manifest,
    )


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        await session.commit()

    auth_path = tmp_path / "shae.json"
    gate_path = tmp_path / "p8t-gate.json"
    auth_path.write_text(json.dumps(authorization_document(ctx)), encoding="utf-8")
    gate_path.write_text(json.dumps(source_gate_document(ctx)), encoding="utf-8")

    @asynccontextmanager
    async def _session():
        async with p9q_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_activate_shadow_transition"
        ".get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "authorization_json": str(auth_path),
        "source_gate_json": str(gate_path),
        "authorization_journal": str(ctx.authorization_journal),
        "activation_journal": str(ctx.activation_journal),
        "apply_manifest": str(ctx.apply_manifest),
    }


def _args(seeded, **overrides) -> Namespace:
    base = dict(
        command="preflight",
        authorization_json=seeded["authorization_json"],
        authorization_journal_path=seeded["authorization_journal"],
        activation_journal_path=seeded["activation_journal"],
        source_gate_json=seeded["source_gate_json"],
        now=P9S_NOW.isoformat(),
        apply_manifest_path=seeded["apply_manifest"],
        json=True,
        operator_principal=DESIGNATED_OPERATOR,
        operator_display_name=OPERATOR_DISPLAY_NAME,
        reason=APPLY_REASON,
        output_json=None,
        output_md=None,
    )
    base.update(overrides)
    return Namespace(**base)


async def test_export_json_states_the_single_operator_governance(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    payload = export_activate_shadow_transition_apply_json(result.evidence)
    assert payload["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert payload["one_real_operator"] is True
    assert payload["two_time_separated_confirmations"] is True
    assert payload["second_operator_required"] is False
    assert payload["co_operator_present"] is False
    assert payload["ranking_replacement_blocked"] is True
    assert payload["adopted_ranking_authoritative"] is False
    assert payload["order_oms_kis_broker_blocked"] is True
    assert payload["order_oms_kis_network_calls"] == 0

    inner = payload["activate_shadow_transition_apply"]
    assert inner["status"] == "SHADOW_ACTIVATION_APPLIED"
    assert inner["resulting_activation_state"] == "SHADOW_ACTIVE"
    assert inner["resulting_output_mode"] == "DUAL_WRITE_SHADOW"
    assert inner["required_real_operator_count"] == 1
    assert inner["co_operator_required"] is False


async def test_export_is_secret_safe(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    text = json.dumps(
        export_activate_shadow_transition_apply_json(result.evidence)
    ).lower()
    markdown = render_activate_shadow_transition_apply_markdown(result.evidence).lower()
    for marker in SECRET_MARKERS:
        assert marker not in text
        assert marker not in markdown


async def test_markdown_reports_one_operator_and_no_order_permission(
    p9q_database, tmp_path
):
    async with p9q_database["factory"]() as session:
        ctx = await authorized_context_p9s(session, tmp_path)
        result = await _apply(session, ctx)

    text = render_activate_shadow_transition_apply_markdown(result.evidence)
    assert "one real decision-maker/operator" in text
    assert "No second operator was requested, generated, simulated, or inferred." in text
    assert "does not make the adopted ranking authoritative" in text
    assert "does not authorize order submission" in text
    assert "SINGLE_OPERATOR_TWO_STEP" in text
    assert "Second operator required: false" in text
    assert "Co-operator present: false" in text
    assert "Adopted ranking authoritative: false" in text


async def test_cli_exposes_no_dual_operator_surface():
    """There is no way to ask this CLI for a second operator."""
    parser = build_parser()
    help_text = parser.format_help()
    for banned in ("--co-operator", "--second-operator", "--governance-mode"):
        assert banned not in help_text

    for command in ("preflight", "apply", "export"):
        sub = parser.parse_args(
            [
                command,
                "--authorization-json",
                "a.json",
                "--authorization-journal-path",
                "shaa.jsonl",
                "--activation-journal-path",
                "p8u.jsonl",
                "--source-gate-json",
                "gate.json",
                "--now",
                P9S_NOW.isoformat(),
            ]
            + (
                ["--operator-principal", DESIGNATED_OPERATOR, "--reason", "go"]
                if command in ("preflight", "apply")
                else []
            )
        )
        assert not hasattr(sub, "co_operator")
        assert not hasattr(sub, "second_operator")
        assert not hasattr(sub, "governance_mode")


async def test_cli_preflight_then_apply_then_export(seeded, capsys, tmp_path):
    before = read_ranking_activation_journal(seeded["activation_journal"])

    code = await run_cli(_args(seeded, command="preflight"))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["blocked"] is False
    assert out["mutated"] is False
    assert out["one_real_operator"] is True
    assert out["second_operator_required"] is False

    # Preflight mutated nothing.
    assert len(read_ranking_activation_journal(seeded["activation_journal"])) == len(
        before
    )

    code = await run_cli(_args(seeded, command="apply"))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["status"] == "SHADOW_ACTIVATION_APPLIED"
    assert out["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert out["co_operator_present"] is False
    assert out["resulting_activation_state"] == "SHADOW_ACTIVE"
    assert out["resulting_output_mode"] == "DUAL_WRITE_SHADOW"
    assert out["adopted_ranking_authoritative"] is False
    assert out["order_oms_kis_network_calls"] == 0

    after = read_ranking_activation_journal(seeded["activation_journal"])
    assert len(after) == len(before) + 1
    assert after[-1].transition_id == out["applied_transition_id"]
    assert after[-1].co_operator_action is None

    out_json = tmp_path / "p9s.json"
    out_md = tmp_path / "p9s.md"
    code = await run_cli(
        _args(
            seeded,
            command="export",
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    capsys.readouterr()
    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["one_real_operator"] is True
    assert exported["second_operator_required"] is False
    assert "No second operator" in out_md.read_text(encoding="utf-8")


async def test_cli_apply_by_another_principal_is_blocked(seeded, capsys):
    code = await run_cli(
        _args(seeded, command="apply", operator_principal=OTHER_OPERATOR)
    )
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 1
    assert out["status"] == "SHADOW_ACTIVATION_APPLY_BLOCKED"
    assert out["same_principal_verified"] is False
    assert out["applied_transition_id"] is None

    journal = read_ranking_activation_journal(seeded["activation_journal"])
    assert journal[-1].action.value == "ARM_DRY_RUN"


async def test_cli_rejects_a_naive_now(seeded, capsys):
    code = await run_cli(_args(seeded, command="apply", now="2026-07-09T04:00:00"))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 3
    assert out["error"] == "P9S_NOW_NOT_AWARE"


async def test_cli_export_without_an_apply_is_not_found(seeded, capsys):
    code = await run_cli(_args(seeded, command="export"))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 2
    assert out["status"] == "NOT_FOUND"
