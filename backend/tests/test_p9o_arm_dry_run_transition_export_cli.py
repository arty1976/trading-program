from __future__ import annotations

import json
from argparse import Namespace
from contextlib import asynccontextmanager
from datetime import datetime

import pytest
import pytest_asyncio

from backend.portfolio.factor_candidate_arm_dry_run_transition_export import (
    export_arm_dry_run_transition_apply_json,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_export import (
    export_stored_arm_dry_run_transition_json,
    render_stored_arm_dry_run_transition_markdown,
)
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.run_factor_candidate_arm_dry_run_transition_review import run_cli
from backend.tests.p9o_fixtures import (
    P9O_NOW,
    applied_arm_dry_run_context,
)


pytestmark = pytest.mark.asyncio


def _args(**overrides) -> Namespace:
    base = dict(
        record=None,
        activation_journal_path=None,
        authorization_journal_path=None,
        source_gate_json=None,
        review_json=None,
        review_policy_json=None,
        status=None,
        export=None,
        output_json=None,
        output_md=None,
        json=True,
    )
    base.update(overrides)
    return Namespace(**base)


@pytest_asyncio.fixture
async def seeded(monkeypatch, p9o_database, tmp_path):
    async with p9o_database["factory"]() as session:
        ctx = await applied_arm_dry_run_context(session, tmp_path)
        await session.commit()

    @asynccontextmanager
    async def _session():
        async with p9o_database["factory"]() as session:
            yield session

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_arm_dry_run_transition_review.get_db_session",
        _session,
    )

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return P9O_NOW if tz is None else P9O_NOW.astimezone(tz)

    monkeypatch.setattr(
        "backend.portfolio.run_factor_candidate_arm_dry_run_transition_review.datetime",
        _FrozenDatetime,
    )

    evidence_path = tmp_path / "p9n-adte.json"
    evidence_path.write_text(
        json.dumps(export_arm_dry_run_transition_apply_json(ctx.evidence)),
        encoding="utf-8",
    )
    gate_path = tmp_path / "p8t-gate.json"
    gate_path.write_text(json.dumps(ctx.item.source_gate_document()), encoding="utf-8")
    return {
        "ctx": ctx,
        "database": p9o_database,
        "evidence_path": evidence_path,
        "gate_path": gate_path,
        "record_args": _args(
            record=str(evidence_path),
            activation_journal_path=str(ctx.activation_journal),
            authorization_journal_path=str(ctx.authorization_journal),
            source_gate_json=str(gate_path),
        ),
    }


async def test_cli_record_and_status(seeded, capsys):
    ctx = seeded["ctx"]
    code = await run_cli(seeded["record_args"])
    output = json.loads(capsys.readouterr().out.strip())
    assert code == 0
    assert output["action"] == "record"
    assert output["apply_id"] == ctx.apply_id
    assert output["transition_lineage_row_count"] == len(ctx.transition_lineage)
    assert output["authorization_lineage_row_count"] == 2
    assert output["p8u_machine_called"] is False

    status_code = await run_cli(_args(status=ctx.apply_id))
    status = json.loads(capsys.readouterr().out.strip())
    assert status_code == 0
    assert status["evidence_status"] == "ARM_DRY_RUN_TRANSITION_CLOSED"
    assert status["transition_applied"] is True
    assert status["order_oms_kis_broker_calls"] == 0


async def test_cli_review_disputes_and_export_writes_files(seeded, tmp_path, capsys):
    ctx = seeded["ctx"]
    await run_cli(seeded["record_args"])
    capsys.readouterr()

    review_path = tmp_path / "review.json"
    review_path.write_text(
        json.dumps(
            {
                "apply_id": ctx.apply_id,
                "operator_name": "bob",
                "decision": "DISPUTE",
                "reason": "pause",
            }
        ),
        encoding="utf-8",
    )
    review_code = await run_cli(_args(review_json=str(review_path)))
    review = json.loads(capsys.readouterr().out.strip())
    assert review_code == 0
    assert review["decision"] == "DISPUTE"

    export_json = tmp_path / "p9o.json"
    export_md = tmp_path / "p9o.md"
    export_code = await run_cli(
        _args(export=ctx.apply_id, output_json=str(export_json), output_md=str(export_md))
    )
    output = json.loads(capsys.readouterr().out.strip())
    assert export_code == 1
    assert output["evidence_status"] == "ARM_DRY_RUN_CLOSE_DISPUTED"
    exported = json.loads(export_json.read_text(encoding="utf-8"))
    assert exported["evidence_status"] == "ARM_DRY_RUN_CLOSE_DISPUTED"
    assert exported["order_oms_kis_broker_calls"] == 0
    assert "ARM_DRY_RUN Transition Persistence Review" in export_md.read_text(
        encoding="utf-8"
    )


async def test_export_helpers_are_secret_safe(seeded):
    ctx = seeded["ctx"]
    async with seeded["database"]["factory"]() as session:
        await ArmDryRunTransitionRepository(session).record_apply(
            ctx.evidence,
            transition_lineage=ctx.transition_lineage,
            authorization_lineage=ctx.authorization_lineage,
            source_gate=ctx.source_gate,
            now=P9O_NOW,
        )
        stored = await ArmDryRunTransitionRepository(session).get_apply(
            ctx.apply_id, now=P9O_NOW
        )
    exported = export_stored_arm_dry_run_transition_json(stored)
    text = json.dumps(exported).lower()
    for secret in ("token", "secret", "account_number", "hashkey", "tr_id"):
        assert secret not in text
    assert "ARM_DRY_RUN" in render_stored_arm_dry_run_transition_markdown(stored)
