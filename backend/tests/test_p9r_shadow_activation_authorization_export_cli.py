from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_shadow_activation_authorization_export import (
    export_shadow_activation_authorization_action_json,
    export_shadow_activation_authorization_json,
    export_shadow_activation_authorization_state_json,
    render_shadow_activation_authorization_markdown,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationActionType,
)
from backend.portfolio.run_factor_candidate_shadow_activation_authorization import (
    run_cli,
)
from backend.tests.p9r_fixtures import (
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9R_AFTER_COOLDOWN,
    P9R_AFTER_TTL,
    P9R_BEFORE_COOLDOWN,
    P9R_NOW,
    clean_context_p9r,
    confirm,
    initiate,
    make_action,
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


def _evaluate(ctx, *, now=P9R_NOW):
    return evaluate_shadow_activation_authorization(
        ctx.stored,
        journal_state=replay_shadow_activation_authorization_journal(ctx.journal_path),
        activation_lineage=ctx.live_lineage,
        now=now,
        policy=ctx.policy,
    )


def _authorize(ctx):
    initiate(ctx)
    confirm(ctx, now=P9R_AFTER_COOLDOWN)
    return _evaluate(ctx, now=P9R_AFTER_COOLDOWN)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        await session.commit()

    @asynccontextmanager
    async def _session():
        async with p9q_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_shadow_activation_authorization"
        ".get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "readiness_id": ctx.readiness_id,
        "journal": str(ctx.journal_path),
        "activation_journal": str(ctx.readiness_ctx.activation_journal),
    }


def _args(seeded, **overrides) -> Namespace:
    base = dict(
        command="status",
        readiness_id=seeded["readiness_id"],
        journal_path=seeded["journal"],
        activation_journal_path=seeded["activation_journal"],
        policy_json=None,
        designated_operator=DESIGNATED_OPERATOR,
        cooldown_seconds=None,
        ttl_seconds=None,
        now=P9R_NOW.isoformat(),
        json=True,
        action=None,
        operator_principal=None,
        operator_display_name=None,
        reason=None,
        output_json=None,
        output_md=None,
    )
    base.update(overrides)
    return Namespace(**base)


async def test_export_json_pins_the_safety_boundary(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _authorize(ctx)

    payload = export_shadow_activation_authorization_json(evidence)
    assert payload["single_operator_two_step"] is True
    assert payload["two_person_approval"] is False
    assert payload["activate_shadow_apply_blocked"] is True
    assert payload["shadow_dual_write_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["order_oms_kis_network_calls"] == 0
    assert payload["transition_applied"] is False
    assert payload["activate_shadow_applied"] is False
    assert payload["shadow_activated"] is False
    assert payload["dual_write_started"] is False

    inner = payload["shadow_activation_authorization"]
    assert inner["status"] == "SHADOW_ACTIVATION_AUTHORIZED"
    assert inner["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert inner["proposed_action"] == "ACTIVATE_SHADOW"
    assert inner["proposed_from_state"] == "DRY_RUN_ARMED"
    assert inner["proposed_to_state"] == "SHADOW_ACTIVE"
    assert inner["proposed_output_mode"] == "DUAL_WRITE_SHADOW"
    assert inner["required_operator_count"] == 1
    assert inner["completed_confirmation_count"] == 2
    assert inner["shadow_activation_authorized"] is True


async def test_export_json_is_secret_safe(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _authorize(ctx)

    text = json.dumps(export_shadow_activation_authorization_json(evidence)).lower()
    for marker in SECRET_MARKERS:
        assert marker not in text


async def test_action_and_state_exports(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        record = make_action(
            ctx, ShadowActivationAuthorizationActionType.INITIATE, now=P9R_NOW
        )
        action_payload = export_shadow_activation_authorization_action_json(record)
        _authorize(ctx)
        state_payload = export_shadow_activation_authorization_state_json(
            replay_shadow_activation_authorization_journal(ctx.journal_path)
        )

    assert action_payload["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert action_payload["two_person_approval"] is False
    assert action_payload["activate_shadow_apply_blocked"] is True
    assert (
        action_payload["shadow_activation_authorization_action"]["binding"][
            "readiness_id"
        ]
        == ctx.readiness_id
    )
    assert state_payload["shadow_activation_authorization_state"]["lifecycle"] == (
        "AUTHORIZED"
    )
    assert state_payload["activate_shadow_apply_blocked"] is True


async def test_markdown_states_the_single_operator_governance(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _authorize(ctx)

    text = render_shadow_activation_authorization_markdown(evidence)
    assert "one real operator through two separate, time-separated confirmations" in text
    assert "It is not a two-person approval." in text
    assert "It does not apply ACTIVATE_SHADOW." in text
    assert "SINGLE_OPERATOR_TWO_STEP" in text
    assert "SHADOW_ACTIVATION_AUTHORIZED" in text
    assert "ACTIVATE_SHADOW applied: false" in text
    assert "Dual-write started: false" in text
    for marker in SECRET_MARKERS:
        assert marker not in text.lower()


async def test_markdown_for_a_non_authorized_evidence(p9q_database, tmp_path):
    async with p9q_database["factory"]() as session:
        ctx = await clean_context_p9r(session, tmp_path)
        evidence = _evaluate(ctx)

    text = render_shadow_activation_authorization_markdown(evidence)
    assert "NOT authorized for shadow activation" in text


async def test_cli_two_step_authorization_exit_codes(seeded, capsys):
    pending = await run_cli(_args(seeded, command="status"))
    out = json.loads(capsys.readouterr().out.strip())
    assert pending == 2
    assert out["status"] == "AUTHORIZATION_PENDING"

    code = await run_cli(
        _args(
            seeded,
            command="action",
            action="INITIATE",
            operator_principal=DESIGNATED_OPERATOR,
            reason="start the two-step",
        )
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["action"] == "INITIATE"
    assert out["single_operator_two_step"] is True
    assert out["two_person_approval"] is False
    assert out["activate_shadow_applied"] is False

    awaiting = await run_cli(_args(seeded, command="status"))
    out = json.loads(capsys.readouterr().out.strip())
    assert awaiting == 2
    assert out["status"] == "AUTHORIZATION_AWAITING_CONFIRMATION"
    assert out["completed_confirmation_count"] == 1

    code = await run_cli(
        _args(
            seeded,
            command="action",
            action="CONFIRM",
            operator_principal=DESIGNATED_OPERATOR,
            reason="confirm after cooldown",
            now=P9R_AFTER_COOLDOWN.isoformat(),
        )
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["action"] == "CONFIRM"

    authorized = await run_cli(
        _args(seeded, command="status", now=P9R_AFTER_COOLDOWN.isoformat())
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert authorized == 0
    assert out["status"] == "SHADOW_ACTIVATION_AUTHORIZED"
    assert out["shadow_activation_authorized"] is True
    assert out["completed_confirmation_count"] == 2
    assert out["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert out["transition_applied"] is False
    assert out["activate_shadow_applied"] is False
    assert out["order_oms_kis_network_calls"] == 0


async def test_cli_confirm_before_cooldown_exits_five(seeded, capsys):
    await run_cli(
        _args(
            seeded,
            command="action",
            action="INITIATE",
            operator_principal=DESIGNATED_OPERATOR,
            reason="start",
        )
    )
    capsys.readouterr()

    code = await run_cli(
        _args(
            seeded,
            command="action",
            action="CONFIRM",
            operator_principal=DESIGNATED_OPERATOR,
            reason="too early",
            now=P9R_BEFORE_COOLDOWN.isoformat(),
        )
    )
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 5
    assert "COOLDOWN_NOT_ELAPSED" in out["reason"]


async def test_cli_confirm_by_another_principal_is_refused(seeded, capsys):
    await run_cli(
        _args(
            seeded,
            command="action",
            action="INITIATE",
            operator_principal=DESIGNATED_OPERATOR,
            reason="start",
        )
    )
    capsys.readouterr()

    code = await run_cli(
        _args(
            seeded,
            command="action",
            action="CONFIRM",
            operator_principal=OTHER_OPERATOR,
            reason="not my authorization",
            now=P9R_AFTER_COOLDOWN.isoformat(),
        )
    )
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 4
    assert "PRINCIPAL_MISMATCH" in out["reason"]


async def test_cli_expired_confirmation_window(seeded, capsys):
    await run_cli(
        _args(
            seeded,
            command="action",
            action="INITIATE",
            operator_principal=DESIGNATED_OPERATOR,
            reason="start",
        )
    )
    capsys.readouterr()

    code = await run_cli(_args(seeded, command="status", now=P9R_AFTER_TTL.isoformat()))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 1
    assert out["status"] == "AUTHORIZATION_EXPIRED"
    assert out["authorization_within_ttl"] is False


async def test_cli_withdraw_revokes_authorization(seeded, capsys):
    for action, when in (
        ("INITIATE", P9R_NOW),
        ("CONFIRM", P9R_AFTER_COOLDOWN),
        ("WITHDRAW", P9R_AFTER_TTL),
    ):
        code = await run_cli(
            _args(
                seeded,
                command="action",
                action=action,
                operator_principal=DESIGNATED_OPERATOR,
                reason=f"{action.lower()} step",
                now=when.isoformat(),
            )
        )
        assert code == 0
        capsys.readouterr()

    code = await run_cli(_args(seeded, command="status", now=P9R_AFTER_TTL.isoformat()))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 1
    assert out["status"] == "AUTHORIZATION_WITHDRAWN"
    assert out["shadow_activation_authorized"] is False


async def test_cli_export_writes_secret_safe_files(seeded, tmp_path, capsys):
    for action, when in (("INITIATE", P9R_NOW), ("CONFIRM", P9R_AFTER_COOLDOWN)):
        await run_cli(
            _args(
                seeded,
                command="action",
                action=action,
                operator_principal=DESIGNATED_OPERATOR,
                reason="two-step",
                now=when.isoformat(),
            )
        )
    capsys.readouterr()

    out_json = tmp_path / "p9r.json"
    out_md = tmp_path / "p9r.md"
    code = await run_cli(
        _args(
            seeded,
            command="export",
            now=P9R_AFTER_COOLDOWN.isoformat(),
            output_json=str(out_json),
            output_md=str(out_md),
        )
    )
    capsys.readouterr()

    assert code == 0
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["single_operator_two_step"] is True
    assert exported["two_person_approval"] is False
    assert (
        exported["shadow_activation_authorization"]["proposed_action"]
        == "ACTIVATE_SHADOW"
    )
    markdown = out_md.read_text(encoding="utf-8")
    assert "It is not a two-person approval." in markdown
    for marker in SECRET_MARKERS:
        assert marker not in json.dumps(exported).lower()
        assert marker not in markdown.lower()


async def test_cli_missing_readiness_returns_not_found(seeded, capsys):
    code = await run_cli(
        _args(seeded, command="status", readiness_id="SARE-" + "0" * 24)
    )
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 2
    assert out["status"] == "NOT_FOUND"


async def test_cli_rejects_a_naive_now(seeded, capsys):
    code = await run_cli(_args(seeded, command="status", now="2026-07-09T03:00:00"))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 3
    assert out["error"] == "P9R_NOW_NOT_AWARE"


async def test_cli_never_confirms_in_the_initiate_invocation(seeded, capsys):
    code = await run_cli(
        _args(
            seeded,
            command="action",
            action="INITIATE",
            operator_principal=DESIGNATED_OPERATOR,
            reason="start",
        )
    )
    assert code == 0
    capsys.readouterr()

    status = await run_cli(_args(seeded, command="status"))
    out = json.loads(capsys.readouterr().out.strip())

    assert status == 2
    assert out["status"] == "AUTHORIZATION_AWAITING_CONFIRMATION"
    assert out["confirmed_at"] is None
    assert out["shadow_activation_authorized"] is False
