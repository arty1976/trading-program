from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_export import (
    export_confirm_rollback_authorization_json,
)
from backend.portfolio.factor_candidate_confirm_transition_applier import (
    apply_confirm_rollback_transition,
)
from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    CandidateConfirmTransitionContractError,
    confirm_transition_authorization_from_document,
)
from backend.portfolio.factor_candidate_confirm_transition_export import (
    export_confirm_transition_apply_json,
    render_confirm_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_confirm_transition_manifest import (
    CandidateConfirmTransitionManifestError,
    append_confirm_transition_apply_evidence,
    read_confirm_transition_apply_manifest,
)
from backend.tests.p9d_fixtures import P9D_NOW, authorized_confirm_context


pytestmark = pytest.mark.asyncio


async def _applied(session, tmp_path, *, operator="alice"):
    ctx = await authorized_confirm_context(session, tmp_path)
    result = await apply_confirm_rollback_transition(
        session,
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="confirm the rollback",
        now=P9D_NOW,
    )
    return ctx, result


async def test_export_json_blocked_pins(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path)
    payload = export_confirm_transition_apply_json(result.evidence)
    assert payload["rollback_executed"] is False
    assert payload["rollback_execution_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["order_oms_kis_calls"] == 0
    inner = payload["confirm_transition_apply"]
    assert inner["status"] == "ROLLED_BACK_APPLIED"
    # transition_applied may be true here -- that is the whole point of P9D.
    assert inner["transition_applied"] is True
    assert inner["rollback_executed"] is False
    assert inner["resulting_output_mode"] == "NONE"


async def test_export_json_is_secret_safe(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path)
    text = json.dumps(export_confirm_transition_apply_json(result.evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


async def test_markdown_says_no_system_rollback(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path)
    markdown = render_confirm_transition_apply_markdown(result.evidence)
    assert "P9D CONFIRM_ROLLBACK Transition Apply" in markdown
    assert "ROLLBACK_REQUESTED -> ROLLED_BACK" in markdown
    assert "closing the shadow dual-write" in markdown
    assert "no system rollback" in markdown
    assert "Rollback executed: false" in markdown
    assert "Order / OMS / KIS path touched: no" in markdown


async def test_markdown_for_blocked_apply(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path, operator="mallory")
    markdown = render_confirm_transition_apply_markdown(result.evidence)
    assert "NOT applied" in markdown
    assert "journal is unchanged" in markdown


async def test_manifest_append_is_idempotent(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path)
    manifest = tmp_path / "apply.jsonl"
    append_confirm_transition_apply_evidence(manifest, result.evidence)
    append_confirm_transition_apply_evidence(manifest, result.evidence)
    assert len(read_confirm_transition_apply_manifest(manifest)) == 1


async def test_manifest_row_tamper_detected(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        _, result = await _applied(session, tmp_path)
    manifest = tmp_path / "apply.jsonl"
    append_confirm_transition_apply_evidence(manifest, result.evidence)
    row = json.loads(manifest.read_text(encoding="utf-8").splitlines()[0])
    row["confirm_transition_apply"]["applier_operator_name"] = "mallory"
    manifest.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(CandidateConfirmTransitionManifestError) as exc:
        read_confirm_transition_apply_manifest(manifest)
    assert "CORRUPT" in str(exc.value)


async def test_authorization_document_roundtrip(p9b_database, tmp_path):
    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
    document = export_confirm_rollback_authorization_json(ctx.authorization)
    parsed = confirm_transition_authorization_from_document(document)
    assert parsed.authorization_id == ctx.authorization.authorization_id


async def test_unauthorized_document_rejected(p9b_database, tmp_path):
    """A pending P9C authorization must never enter the P9D applier."""
    from backend.portfolio.factor_candidate_confirm_authorization_gate import (
        evaluate_confirm_rollback_authorization,
    )
    from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
        ConfirmAuthorizationJournalState,
    )
    from backend.portfolio.factor_candidate_confirm_authorization_models import (
        ConfirmAuthorizationLifecycle,
    )
    from backend.portfolio.factor_candidate_ranking_activation_manifest import (
        replay_ranking_activation_journal,
    )
    from backend.portfolio.factor_candidate_rollback_transition_repository import (
        RollbackTransitionRepository,
    )

    async with p9b_database["factory"]() as session:
        ctx = await authorized_confirm_context(session, tmp_path)
        stored = await RollbackTransitionRepository(session).get_apply(ctx.apply_id)
    pending = evaluate_confirm_rollback_authorization(
        stored.confirm_candidates[0],
        ConfirmAuthorizationJournalState(
            lifecycle=ConfirmAuthorizationLifecycle.PENDING, action_count=0
        ),
        replay_ranking_activation_journal(ctx.activation_journal),
        now=P9D_NOW,
    )
    document = {"confirm_rollback_authorization": pending.model_dump(mode="json")}
    with pytest.raises(CandidateConfirmTransitionContractError) as exc:
        confirm_transition_authorization_from_document(document)
    assert "NOT_AUTHORIZED" in str(exc.value)
