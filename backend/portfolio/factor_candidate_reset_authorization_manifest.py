"""Append-only hash-chained JSONL journal for P9H authorization actions.

The journal is the single source of truth for one closed rollback chain's RESET
authorization lifecycle: replaying it from the first row deterministically
reproduces the approver set and the lifecycle state. Rows are validated,
chain-checked (sequence index, previous-action linkage, close-evidence binding),
and re-fingerprinted on every read, so any edit of a persisted row is rejected
fail-closed. Approvals must come from distinct operators, and no row may follow a
terminal REJECT or WITHDRAW.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    assert_reset_authorization_action_safe,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    ResetAuthorizationAction,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationLifecycle,
)


class CandidateResetAuthorizationManifestError(RuntimeError):
    """Raised when the P9H journal is unsafe, corrupt, or chain-broken."""


class ResetAuthorizationJournalState(BaseModel):
    """Derived (non-persisted) current state of one authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    close_apply_id: str | None = None
    close_fingerprint: str | None = None
    lifecycle: ResetAuthorizationLifecycle
    action_count: int
    last_action_id: str | None = None
    approver_names: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    reset_applied: bool = False
    rollback_executed: bool = False
    ranking_replacement_blocked: bool = True


def _empty_state() -> ResetAuthorizationJournalState:
    return ResetAuthorizationJournalState(
        lifecycle=ResetAuthorizationLifecycle.PENDING, action_count=0
    )


def read_reset_authorization_journal(
    path: str | Path,
) -> list[ResetAuthorizationActionEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    actions: list[ResetAuthorizationActionEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["reset_authorization_action"]
            evidence = ResetAuthorizationActionEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_CORRUPT") from exc
        try:
            assert_reset_authorization_action_safe(evidence)
        except Exception as exc:
            raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_UNSAFE") from exc
        _assert_chain_link(actions, evidence)
        actions.append(evidence)
    return actions


def derive_reset_authorization_state(
    actions: list[ResetAuthorizationActionEvidence],
) -> ResetAuthorizationJournalState:
    if not actions:
        return _empty_state()
    approvers: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    for evidence in actions:
        operator = evidence.operator_action
        if operator.action is ResetAuthorizationAction.APPROVE:
            approvers.append(operator.operator_name)
            if first_approved_at is None:
                first_approved_at = operator.recorded_at
            last_approved_at = operator.recorded_at
        elif operator.action is ResetAuthorizationAction.REJECT:
            rejected_by = operator.operator_name
            break
        else:
            withdrawn_by = operator.operator_name
            break

    if rejected_by is not None:
        lifecycle = ResetAuthorizationLifecycle.REJECTED
    elif withdrawn_by is not None:
        lifecycle = ResetAuthorizationLifecycle.WITHDRAWN
    elif len(approvers) >= REQUIRED_APPROVAL_COUNT:
        lifecycle = ResetAuthorizationLifecycle.AUTHORIZED
    elif approvers:
        lifecycle = ResetAuthorizationLifecycle.PARTIALLY_APPROVED
    else:
        lifecycle = ResetAuthorizationLifecycle.PENDING

    last = actions[-1]
    return ResetAuthorizationJournalState(
        close_apply_id=last.close_apply_id,
        close_fingerprint=last.close_fingerprint,
        lifecycle=lifecycle,
        action_count=len(actions),
        last_action_id=last.action_id,
        approver_names=approvers,
        first_approved_at=first_approved_at,
        last_approved_at=last_approved_at,
        rejected_by=rejected_by,
        withdrawn_by=withdrawn_by,
    )


def replay_reset_authorization_journal(
    path: str | Path,
) -> ResetAuthorizationJournalState:
    return derive_reset_authorization_state(read_reset_authorization_journal(path))


def append_reset_authorization_action(
    path: str | Path,
    evidence: ResetAuthorizationActionEvidence,
) -> Path:
    try:
        assert_reset_authorization_action_safe(evidence)
    except Exception as exc:
        raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    actions = read_reset_authorization_journal(target)
    for existing in actions:
        if existing.action_id != evidence.action_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateResetAuthorizationManifestError(
                "P9H_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(actions, evidence)
    from backend.portfolio.factor_candidate_reset_authorization_export import (
        export_reset_authorization_action_json,
    )

    entry = export_reset_authorization_action_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    actions: list[ResetAuthorizationActionEvidence],
    evidence: ResetAuthorizationActionEvidence,
) -> None:
    if not actions:
        if evidence.sequence_index != 0 or evidence.previous_action_id is not None:
            raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_CHAIN_BROKEN")
        return
    last = actions[-1]
    if (
        evidence.sequence_index != last.sequence_index + 1
        or evidence.previous_action_id != last.action_id
    ):
        raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_CHAIN_BROKEN")
    if (
        evidence.close_apply_id != last.close_apply_id
        or evidence.close_fingerprint != last.close_fingerprint
    ):
        raise CandidateResetAuthorizationManifestError("P9H_JOURNAL_CLOSE_MISMATCH")

    state = derive_reset_authorization_state(actions)
    if state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateResetAuthorizationManifestError("P9H_AUTHORIZATION_CLOSED")
    if evidence.operator_action.action is ResetAuthorizationAction.APPROVE:
        if state.lifecycle is ResetAuthorizationLifecycle.AUTHORIZED:
            raise CandidateResetAuthorizationManifestError("P9H_ALREADY_AUTHORIZED")
        if evidence.operator_action.operator_name in state.approver_names:
            raise CandidateResetAuthorizationManifestError("P9H_DUPLICATE_APPROVER")
