"""P9U secret-safe export and CLI record/status/review/export flow."""

from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_export import (
    export_stored_shadow_dual_write_capture_readiness_json,
    render_stored_shadow_dual_write_capture_readiness_markdown,
)
from backend.portfolio.run_factor_candidate_shadow_dual_write_capture_readiness import (
    run_cli,
)
from backend.tests.p9u_fixtures import (
    OPERATOR_PRINCIPAL,
    P9U_NOW,
    build_and_record_p9u,
    capture_prerequisites,
    get_p9u,
    ready_context_p9u,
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


async def test_export_states_readiness_and_safety(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    payload = export_stored_shadow_dual_write_capture_readiness_json(stored)
    assert payload["readiness_status"] == "DUAL_WRITE_CAPTURE_READY_CANDIDATE"
    assert payload["governance_mode"] == "SINGLE_OPERATOR_TWO_STEP"
    assert payload["one_real_operator"] is True
    assert payload["second_operator_required"] is False
    assert payload["capture_authorized"] is False
    assert payload["capture_started"] is False
    assert payload["p8v_called"] is False
    assert payload["p8w_called"] is False
    assert payload["shadow_output_consumed"] is False
    assert payload["adopted_ranking_authoritative"] is False
    assert payload["order_oms_kis_broker_blocked"] is True
    assert payload["order_oms_kis_network_calls"] == 0
    assert payload["shadow_currently_active"] is True


async def test_export_is_secret_safe(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    text = json.dumps(
        export_stored_shadow_dual_write_capture_readiness_json(stored)
    ).lower()
    markdown = render_stored_shadow_dual_write_capture_readiness_markdown(stored).lower()
    for marker in SECRET_MARKERS:
        assert marker not in text
        assert marker not in markdown
    assert "readiness evidence only" in markdown


async def test_markdown_states_readiness_meaning(p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        evidence, _, _ = await build_and_record_p9u(session, ctx)
        stored = await get_p9u(
            session, evidence.readiness_id, live_lineage=ctx.live_lineage,
            prerequisites=ctx.prerequisites,
        )
    text = render_stored_shadow_dual_write_capture_readiness_markdown(stored)
    assert "P8V/P8W have not executed" in text
    assert "one real decision-maker/operator" in text
    assert "Capture authorized: false" in text
    assert "Shadow output consumed: false" in text


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9u_database, tmp_path):
    async with p9u_database["factory"]() as session:
        ctx = await ready_context_p9u(session, tmp_path)
        await session.commit()

    prereq_path = tmp_path / "prereq.json"
    prereq_path.write_text(
        json.dumps(ctx.prerequisites.model_dump(mode="json")), encoding="utf-8"
    )

    @asynccontextmanager
    async def _session():
        async with p9u_database["factory"]() as session:
            yield session
            await session.commit()

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_shadow_dual_write_capture_readiness"
        ".get_db_session",
        _session,
    )
    return {
        "ctx": ctx,
        "apply_id": ctx.apply_id,
        "prereq_json": str(prereq_path),
        "activation_journal": str(ctx.p9t_ctx.activation_journal),
    }


def _record_args(seeded, **overrides) -> Namespace:
    base = dict(
        command="record",
        apply_id=seeded["apply_id"],
        live_activation_journal_path=seeded["activation_journal"],
        prerequisites_json=seeded["prereq_json"],
        source_gate_json=None,
        now=P9U_NOW.isoformat(),
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


def _args(seeded, command, **overrides) -> Namespace:
    base = dict(
        command=command,
        readiness_id=None,
        live_activation_journal_path=seeded["activation_journal"],
        prerequisites_json=seeded["prereq_json"],
        now=P9U_NOW.isoformat(),
        json=True,
    )
    if command == "review":
        base.update(
            decision="ACK", operator_principal=OPERATOR_PRINCIPAL, reason="reviewed"
        )
    if command == "export":
        base.update(output_json=None, output_md=None)
    base.update(overrides)
    return Namespace(**base)


async def test_cli_record_status_review_export(seeded, capsys, tmp_path):
    code = await run_cli(_record_args(seeded))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["stored"] is True
    assert out["source_status"] == "DUAL_WRITE_CAPTURE_READY_CANDIDATE"
    assert out["p8v_called"] is False
    assert out["p8w_called"] is False
    readiness_id = out["readiness_id"]

    code = await run_cli(_args(seeded, "status", readiness_id=readiness_id))
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["readiness_status"] == "DUAL_WRITE_CAPTURE_READY_CANDIDATE"
    assert out["shadow_currently_active"] is True
    assert out["capture_readiness_candidate"] is True
    assert out["capture_authorized"] is False

    code = await run_cli(
        _args(seeded, "review", readiness_id=readiness_id, decision="DISPUTE",
              reason="hold")
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert out["readiness_status"] == "DUAL_WRITE_CAPTURE_READINESS_DISPUTED"

    out_json = tmp_path / "p9u.json"
    out_md = tmp_path / "p9u.md"
    code = await run_cli(
        _args(seeded, "export", readiness_id=readiness_id,
              output_json=str(out_json), output_md=str(out_md))
    )
    capsys.readouterr()
    assert code == 1  # DISPUTED is not a ready candidate
    exported = json.loads(out_json.read_text(encoding="utf-8"))
    assert exported["readiness_status"] == "DUAL_WRITE_CAPTURE_READINESS_DISPUTED"
    assert "readiness evidence only" in out_md.read_text(encoding="utf-8").lower()


async def test_cli_status_not_found(seeded, capsys):
    code = await run_cli(
        _args(seeded, "status", readiness_id="DCRE-" + "0" * 24)
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert out["status"] == "NOT_FOUND"


async def test_cli_rejects_a_naive_now(seeded, capsys):
    code = await run_cli(
        _args(seeded, "status", readiness_id="DCRE-" + "0" * 24,
              now="2026-07-15T05:00:00")
    )
    out = json.loads(capsys.readouterr().out.strip())
    assert code == 3
    assert out["error"] == "P9U_NOW_NOT_AWARE"
