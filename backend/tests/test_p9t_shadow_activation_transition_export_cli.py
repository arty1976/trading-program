from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_activate_shadow_transition_export import (
    export_activate_shadow_transition_apply_json,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_export import (
    export_stored_shadow_activation_transition_json,
    render_stored_shadow_activation_transition_markdown,
)
from backend.portfolio.run_factor_candidate_shadow_activation_transition_review import (
    run_cli,
)
from backend.tests.p9t_fixtures import (
    DESIGNATED_OPERATOR,
    P9T_NOW,
    REVIEWER_PRINCIPAL,
    applied_context_p9t,
    get_p9t,
    record_p9t,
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


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await session.commit()

    apply_path = tmp_path / "sate.json"
    gate_path = tmp_path / "p8t-gate.json"
    apply_path.write_text(
        json.dumps(export_activate_shadow_transition_apply_json(ctx.evidence)),
        encoding="utf-8",
    )
    gate_path.write_text(
        json.dumps(export_candidate_ranking_rollout_json(ctx.source_gate)),
        encoding="utf-8",
    )

    @asynccontextmanager
    async def _session():
        # Mirror the real get_db_session: commit on clean exit, so a `record` in one
        # CLI invocation is visible to the `status` in the next.
        async with p9t_database["factory"]() as session:
            yield session
            await session.commit()

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_shadow_activation_transition_review"
        ".get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "apply_id": ctx.apply_id,
        "apply_json": str(apply_path),
        "source_gate_json": str(gate_path),
        "activation_journal": str(ctx.activation_journal),
        "authorization_journal": str(ctx.authorization_journal),
    }


def _record_args(seeded, **overrides) -> Namespace:
    base = dict(
        command="record",
        apply_json=seeded["apply_json"],
        activation_journal_path=seeded["activation_journal"],
        authorization_journal_path=seeded["authorization_journal"],
        source_gate_json=seeded["source_gate_json"],
        now=P9T_NOW.isoformat(),
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


def _args(seeded, command, **overrides) -> Namespace:
    base = dict(
        command=command,
        apply_id=seeded["apply_id"],
        live_activation_journal_path=None,
        now=P9T_NOW.isoformat(),
        json=True,
    )
    if command == "review":
        base.update(
            decision="ACK", reviewer_principal=REVIEWER_PRINCIPAL, reason="reviewed"
        )
    if command == "export":
        base.update(output_json=None, output_md=None)
    base.update(overrides)
    return Namespace(**base)


async def test_export_json_states_the_governance_and_safety(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx, live_lineage=ctx.transition_lineage)

    payload = export_stored_shadow_activation_transition_json(stored)
    assert payload["evidence_status"] == "SHADOW_ACTIVATION_TRANSITION_CLOSED"
    assert payload["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert payload["one_real_operator"] is True
    assert payload["second_operator_required"] is False
    assert payload["co_operator_present"] is False
    assert payload["adopted_ranking_authoritative"] is False
    assert payload["ranking_replacement_blocked"] is True
    assert payload["order_oms_kis_broker_blocked"] is True
    assert payload["order_oms_kis_network_calls"] == 0
    assert payload["p8u_machine_called"] is False
    assert payload["p8u_journal_appended"] is False
    assert payload["shaa_journal_appended"] is False
    assert payload["capture_execution_started"] is False

    assert payload["governance_proof"]["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert payload["live"]["shadow_currently_active"] is True
    assert payload["authorization"]["snapshot_prefix_length"] == 2
    versions = {item["schema_version"] for item in payload["transition_lineage"]}
    assert versions == {"p8u.v1", "p8u.v2"}


async def test_export_is_secret_safe(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx)

    text = json.dumps(export_stored_shadow_activation_transition_json(stored)).lower()
    markdown = render_stored_shadow_activation_transition_markdown(stored).lower()
    for marker in SECRET_MARKERS:
        assert marker not in text
        assert marker not in markdown


async def test_markdown_states_the_closed_meaning(p9t_database, tmp_path):
    async with p9t_database["factory"]() as session:
        ctx = await applied_context_p9t(session, tmp_path)
        await record_p9t(session, ctx)
        stored = await get_p9t(session, ctx, live_lineage=ctx.transition_lineage)

    text = render_stored_shadow_activation_transition_markdown(stored)
    assert "It does not mean adopted ranking is authoritative" in text
    assert "one real decision-maker/operator" in text
    assert "No second operator was generated, simulated, or inferred." in text
    assert "P8U machine called: false" in text
    assert "P8U journal appended: false" in text
    assert "SHAA journal appended: false" in text
    assert "Adopted ranking authoritative: false" in text
    assert "Shadow currently active: `true`" in text


async def test_cli_record_status_review_export(seeded, capsys, tmp_path):
    code = await run_cli(_record_args(seeded))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["stored"] is True
    assert out["governance_proof_stored"] is True
    assert out["p8u_journal_appended"] is False
    assert out["shaa_journal_appended"] is False

    code = await run_cli(_args(seeded, "status"))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["close_status"] == "SHADOW_ACTIVATION_TRANSITION_CLOSED"
    assert out["historical_apply_status"] == "SHADOW_ACTIVATION_APPLIED"
    assert out["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert out["second_operator_required"] is False
    assert out["designated_operator_principal_id"] == DESIGNATED_OPERATOR
    assert out["adopted_ranking_authoritative"] is False

    # With the live journal supplied, current shadow state is derived.
    code = await run_cli(
        _args(
            seeded,
            "status",
            live_activation_journal_path=seeded["activation_journal"],
        )
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["shadow_currently_active"] is True
    assert out["applied_transition_is_current_head"] is True

    code = await run_cli(_args(seeded, "review", decision="DISPUTE", reason="hold"))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["decision"] == "DISPUTE"
    assert out["close_status"] == "SHADOW_ACTIVATION_CLOSE_DISPUTED"

    out_json = tmp_path / "p9t.json"
    out_md = tmp_path / "p9t.md"
    code = await run_cli(
        _args(seeded, "export", output_json=str(out_json), output_md=str(out_md))
    )
    capsys.readouterr()
    assert code == 1  # DISPUTED is not a clean close
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["evidence_status"] == "SHADOW_ACTIVATION_CLOSE_DISPUTED"
    assert "It does not mean adopted ranking is authoritative" in out_md.read_text(
        encoding="utf-8"
    )


async def test_cli_status_not_found(seeded, capsys):
    code = await run_cli(_args(seeded, "status", apply_id="SATE-" + "0" * 24))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 2
    assert out["status"] == "NOT_FOUND"


async def test_cli_rejects_a_naive_now(seeded, capsys):
    code = await run_cli(_args(seeded, "status", now="2026-07-09T05:00:00"))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 3
    assert out["error"] == "P9T_NOW_NOT_AWARE"


async def test_cli_record_never_appends_a_journal(seeded, capsys, monkeypatch):
    import backend.portfolio.factor_candidate_ranking_activation_manifest as manifest
    import backend.portfolio.factor_candidate_shadow_activation_authorization_manifest as shaa

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("P9T attempted to append a journal")

    monkeypatch.setattr(manifest, "append_ranking_activation_transition", _forbidden)
    monkeypatch.setattr(
        shaa, "append_shadow_activation_authorization_action", _forbidden
    )

    code = await run_cli(_record_args(seeded))
    out = json.loads(capsys.readouterr().out.strip())

    assert code == 0
    assert out["stored"] is True
