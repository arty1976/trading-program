from __future__ import annotations

import json

import pytest

from backend.portfolio.factor_candidate_rollback_transition_applier import (
    apply_request_rollback_transition,
)
from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    CandidateRollbackTransitionContractError,
    rollback_transition_authorization_from_document,
)
from backend.portfolio.factor_candidate_rollback_transition_export import (
    export_rollback_transition_apply_json,
    render_rollback_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_rollback_transition_manifest import (
    CandidateRollbackTransitionManifestError,
    append_rollback_transition_apply_evidence,
    read_rollback_transition_apply_manifest,
)
from backend.portfolio.factor_candidate_rollback_authorization_export import (
    export_request_rollback_authorization_json,
)
from backend.tests.p9a_fixtures import P9A_NOW, authorized_context


def _applied(tmp_path):
    ctx = authorized_context(tmp_path)
    result = apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name="alice",
        reason="authorized rollback request",
        now=P9A_NOW,
    )
    return ctx, result


def test_export_json_blocked_pins(tmp_path):
    _, result = _applied(tmp_path)
    payload = export_rollback_transition_apply_json(result.evidence)
    assert payload["rollback_executed"] is False
    assert payload["rollback_execution_blocked"] is True
    assert payload["ranking_replacement_blocked"] is True
    assert payload["candidate_selection_replacement_blocked"] is True
    assert payload["order_oms_kis_calls"] == 0
    inner = payload["rollback_transition_apply"]
    assert inner["status"] == "ROLLBACK_REQUESTED_APPLIED"
    # transition_applied may be true here -- that is the whole point of P9A.
    assert inner["transition_applied"] is True
    assert inner["rollback_executed"] is False


def test_export_json_is_secret_safe(tmp_path):
    _, result = _applied(tmp_path)
    text = json.dumps(export_rollback_transition_apply_json(result.evidence)).lower()
    for marker in ("app_secret", "app_key", "token", "password", "account_no"):
        assert marker not in text


def test_markdown_says_no_system_rollback(tmp_path):
    _, result = _applied(tmp_path)
    markdown = render_rollback_transition_apply_markdown(result.evidence)
    assert "P9A REQUEST_ROLLBACK Transition Apply" in markdown
    assert "SHADOW_ACTIVE -> ROLLBACK_REQUESTED" in markdown
    assert "no system rollback was" in markdown
    assert "Rollback executed: false" in markdown
    assert "Order / OMS / KIS path touched: no" in markdown


def test_markdown_for_blocked_apply(tmp_path):
    ctx = authorized_context(tmp_path)
    result = apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name="mallory",
        reason="not an approver",
        now=P9A_NOW,
    )
    markdown = render_rollback_transition_apply_markdown(result.evidence)
    assert "NOT applied" in markdown
    assert "journal is unchanged" in markdown


def test_manifest_append_is_idempotent(tmp_path):
    _, result = _applied(tmp_path)
    manifest = tmp_path / "apply.jsonl"
    append_rollback_transition_apply_evidence(manifest, result.evidence)
    append_rollback_transition_apply_evidence(manifest, result.evidence)
    assert len(read_rollback_transition_apply_manifest(manifest)) == 1


def test_manifest_row_tamper_detected(tmp_path):
    _, result = _applied(tmp_path)
    manifest = tmp_path / "apply.jsonl"
    append_rollback_transition_apply_evidence(manifest, result.evidence)
    row = json.loads(manifest.read_text(encoding="utf-8").splitlines()[0])
    row["rollback_transition_apply"]["applier_operator_name"] = "mallory"
    manifest.write_text(json.dumps(row) + "\n", encoding="utf-8")
    with pytest.raises(CandidateRollbackTransitionManifestError) as exc:
        read_rollback_transition_apply_manifest(manifest)
    assert "CORRUPT" in str(exc.value)


def test_authorization_document_roundtrip(tmp_path):
    ctx = authorized_context(tmp_path)
    document = export_request_rollback_authorization_json(ctx.authorization)
    parsed = rollback_transition_authorization_from_document(document)
    assert parsed.authorization_id == ctx.authorization.authorization_id


def test_unauthorized_document_rejected(tmp_path):
    """A pending P8Z authorization must never enter the P9A applier."""
    from backend.portfolio.factor_candidate_rollback_authorization_gate import (
        evaluate_request_rollback_authorization,
    )
    from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
        RollbackAuthorizationJournalState,
    )
    from backend.portfolio.factor_candidate_rollback_authorization_models import (
        RollbackAuthorizationLifecycle,
    )
    from backend.portfolio.factor_candidate_ranking_activation_manifest import (
        replay_ranking_activation_journal,
    )

    ctx = authorized_context(tmp_path)
    pending = evaluate_request_rollback_authorization(
        ctx.candidate,
        RollbackAuthorizationJournalState(
            lifecycle=RollbackAuthorizationLifecycle.PENDING, action_count=0
        ),
        replay_ranking_activation_journal(ctx.activation_journal),
        now=P9A_NOW,
    )
    document = {"request_rollback_authorization": pending.model_dump(mode="json")}
    with pytest.raises(CandidateRollbackTransitionContractError) as exc:
        rollback_transition_authorization_from_document(document)
    assert "NOT_AUTHORIZED" in str(exc.value)
