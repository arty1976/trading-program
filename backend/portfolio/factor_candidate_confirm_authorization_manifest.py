"""Append-only hash-chained JSONL journal for P9C authorization actions.

The journal is the single source of truth for one confirm candidate's
authorization lifecycle: replaying it from the first row deterministically
reproduces the approver set and the lifecycle state. Rows are validated,
chain-checked (sequence index, previous-action linkage, candidate binding), and
re-fingerprinted on every read, so any edit of a persisted row is rejected
fail-closed. Approvals must come from distinct operators, and no row may follow a
terminal REJECT or WITHDRAW.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_confirm_authorization_contracts import (
    assert_confirm_authorization_action_safe,
)
from backend.portfolio.factor_candidate_confirm_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    ConfirmAuthorizationAction,
    ConfirmAuthorizationActionEvidence,
    ConfirmAuthorizationLifecycle,
)


class CandidateConfirmAuthorizationManifestError(RuntimeError):
    """Raised when the P9C journal is unsafe, corrupt, or chain-broken."""


class ConfirmAuthorizationJournalState(BaseModel):
    """Derived (non-persisted) current state of one authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    confirm_candidate_id: str | None = None
    candidate_fingerprint: str | None = None
    lifecycle: ConfirmAuthorizationLifecycle
    action_count: int
    last_action_id: str | None = None
    approver_names: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    rollback_execution_blocked: bool = True
    ranking_replacement_blocked: bool = True
    transition_applied: bool = False
    rollback_executed: bool = False


def _empty_state() -> ConfirmAuthorizationJournalState:
    return ConfirmAuthorizationJournalState(
        lifecycle=ConfirmAuthorizationLifecycle.PENDING, action_count=0
    )


def read_confirm_authorization_journal(
    path: str | Path,
) -> list[ConfirmAuthorizationActionEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    actions: list[ConfirmAuthorizationActionEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["confirm_authorization_action"]
            evidence = ConfirmAuthorizationActionEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateConfirmAuthorizationManifestError(
                "P9C_JOURNAL_CORRUPT"
            ) from exc
        try:
            assert_confirm_authorization_action_safe(evidence)
        except Exception as exc:
            raise CandidateConfirmAuthorizationManifestError(
                "P9C_JOURNAL_UNSAFE"
            ) from exc
        _assert_chain_link(actions, evidence)
        actions.append(evidence)
    return actions


def derive_confirm_authorization_state(
    actions: list[ConfirmAuthorizationActionEvidence],
) -> ConfirmAuthorizationJournalState:
    if not actions:
        return _empty_state()
    approvers: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    for evidence in actions:
        operator = evidence.operator_action
        if operator.action is ConfirmAuthorizationAction.APPROVE:
            approvers.append(operator.operator_name)
            if first_approved_at is None:
                first_approved_at = operator.recorded_at
            last_approved_at = operator.recorded_at
        elif operator.action is ConfirmAuthorizationAction.REJECT:
            rejected_by = operator.operator_name
            break
        else:
            withdrawn_by = operator.operator_name
            break

    if rejected_by is not None:
        lifecycle = ConfirmAuthorizationLifecycle.REJECTED
    elif withdrawn_by is not None:
        lifecycle = ConfirmAuthorizationLifecycle.WITHDRAWN
    elif len(approvers) >= REQUIRED_APPROVAL_COUNT:
        lifecycle = ConfirmAuthorizationLifecycle.AUTHORIZED
    elif approvers:
        lifecycle = ConfirmAuthorizationLifecycle.PARTIALLY_APPROVED
    else:
        lifecycle = ConfirmAuthorizationLifecycle.PENDING

    last = actions[-1]
    return ConfirmAuthorizationJournalState(
        confirm_candidate_id=last.confirm_candidate_id,
        candidate_fingerprint=last.candidate_fingerprint,
        lifecycle=lifecycle,
        action_count=len(actions),
        last_action_id=last.action_id,
        approver_names=approvers,
        first_approved_at=first_approved_at,
        last_approved_at=last_approved_at,
        rejected_by=rejected_by,
        withdrawn_by=withdrawn_by,
    )


def replay_confirm_authorization_journal(
    path: str | Path,
) -> ConfirmAuthorizationJournalState:
    return derive_confirm_authorization_state(read_confirm_authorization_journal(path))


def append_confirm_authorization_action(
    path: str | Path,
    evidence: ConfirmAuthorizationActionEvidence,
) -> Path:
    try:
        assert_confirm_authorization_action_safe(evidence)
    except Exception as exc:
        raise CandidateConfirmAuthorizationManifestError("P9C_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    actions = read_confirm_authorization_journal(target)
    for existing in actions:
        if existing.action_id != evidence.action_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateConfirmAuthorizationManifestError(
                "P9C_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(actions, evidence)
    from backend.portfolio.factor_candidate_confirm_authorization_export import (
        export_confirm_authorization_action_json,
    )

    entry = export_confirm_authorization_action_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    actions: list[ConfirmAuthorizationActionEvidence],
    evidence: ConfirmAuthorizationActionEvidence,
) -> None:
    if not actions:
        if evidence.sequence_index != 0 or evidence.previous_action_id is not None:
            raise CandidateConfirmAuthorizationManifestError("P9C_JOURNAL_CHAIN_BROKEN")
        return
    last = actions[-1]
    if (
        evidence.sequence_index != last.sequence_index + 1
        or evidence.previous_action_id != last.action_id
    ):
        raise CandidateConfirmAuthorizationManifestError("P9C_JOURNAL_CHAIN_BROKEN")
    if (
        evidence.confirm_candidate_id != last.confirm_candidate_id
        or evidence.candidate_fingerprint != last.candidate_fingerprint
    ):
        raise CandidateConfirmAuthorizationManifestError("P9C_JOURNAL_CANDIDATE_MISMATCH")

    state = derive_confirm_authorization_state(actions)
    if state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateConfirmAuthorizationManifestError("P9C_AUTHORIZATION_CLOSED")
    if evidence.operator_action.action is ConfirmAuthorizationAction.APPROVE:
        if state.lifecycle is ConfirmAuthorizationLifecycle.AUTHORIZED:
            raise CandidateConfirmAuthorizationManifestError("P9C_ALREADY_AUTHORIZED")
        if evidence.operator_action.operator_name in state.approver_names:
            raise CandidateConfirmAuthorizationManifestError("P9C_DUPLICATE_APPROVER")
