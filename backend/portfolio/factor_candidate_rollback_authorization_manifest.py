"""Append-only hash-chained JSONL journal for P8Z authorization actions.

The journal is the single source of truth for one candidate's authorization
lifecycle: replaying it from the first row deterministically reproduces the
approver set and the lifecycle state. Rows are validated, chain-checked
(sequence index, previous-action linkage, candidate binding), and re-fingerprinted
on every read, so any edit of a persisted row is rejected fail-closed. Approvals
must come from distinct operators, and no row may follow a terminal REJECT or
WITHDRAW.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    assert_rollback_authorization_action_safe,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    RollbackAuthorizationAction,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationLifecycle,
)


class CandidateRollbackAuthorizationManifestError(RuntimeError):
    """Raised when the P8Z journal is unsafe, corrupt, or chain-broken."""


class RollbackAuthorizationJournalState(BaseModel):
    """Derived (non-persisted) current state of one authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str | None = None
    candidate_fingerprint: str | None = None
    lifecycle: RollbackAuthorizationLifecycle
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


def _empty_state() -> RollbackAuthorizationJournalState:
    return RollbackAuthorizationJournalState(
        lifecycle=RollbackAuthorizationLifecycle.PENDING,
        action_count=0,
    )


def read_rollback_authorization_journal(
    path: str | Path,
) -> list[RollbackAuthorizationActionEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    actions: list[RollbackAuthorizationActionEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["rollback_authorization_action"]
            evidence = RollbackAuthorizationActionEvidence.model_validate(record)
        except Exception as exc:
            raise CandidateRollbackAuthorizationManifestError(
                "P8Z_JOURNAL_CORRUPT"
            ) from exc
        try:
            assert_rollback_authorization_action_safe(evidence)
        except Exception as exc:
            raise CandidateRollbackAuthorizationManifestError(
                "P8Z_JOURNAL_UNSAFE"
            ) from exc
        _assert_chain_link(actions, evidence)
        actions.append(evidence)
    return actions


def derive_rollback_authorization_state(
    actions: list[RollbackAuthorizationActionEvidence],
) -> RollbackAuthorizationJournalState:
    if not actions:
        return _empty_state()
    approvers: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    for evidence in actions:
        operator = evidence.operator_action
        if operator.action is RollbackAuthorizationAction.APPROVE:
            approvers.append(operator.operator_name)
            if first_approved_at is None:
                first_approved_at = operator.recorded_at
            last_approved_at = operator.recorded_at
        elif operator.action is RollbackAuthorizationAction.REJECT:
            rejected_by = operator.operator_name
            break
        else:
            withdrawn_by = operator.operator_name
            break

    if rejected_by is not None:
        lifecycle = RollbackAuthorizationLifecycle.REJECTED
    elif withdrawn_by is not None:
        lifecycle = RollbackAuthorizationLifecycle.WITHDRAWN
    elif len(approvers) >= REQUIRED_APPROVAL_COUNT:
        lifecycle = RollbackAuthorizationLifecycle.AUTHORIZED
    elif approvers:
        lifecycle = RollbackAuthorizationLifecycle.PARTIALLY_APPROVED
    else:
        lifecycle = RollbackAuthorizationLifecycle.PENDING

    last = actions[-1]
    return RollbackAuthorizationJournalState(
        candidate_id=last.candidate_id,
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


def replay_rollback_authorization_journal(
    path: str | Path,
) -> RollbackAuthorizationJournalState:
    return derive_rollback_authorization_state(read_rollback_authorization_journal(path))


def append_rollback_authorization_action(
    path: str | Path,
    evidence: RollbackAuthorizationActionEvidence,
) -> Path:
    try:
        assert_rollback_authorization_action_safe(evidence)
    except Exception as exc:
        raise CandidateRollbackAuthorizationManifestError("P8Z_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    actions = read_rollback_authorization_journal(target)
    for existing in actions:
        if existing.action_id != evidence.action_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise CandidateRollbackAuthorizationManifestError(
                "P8Z_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(actions, evidence)
    from backend.portfolio.factor_candidate_rollback_authorization_export import (
        export_rollback_authorization_action_json,
    )

    entry = export_rollback_authorization_action_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    actions: list[RollbackAuthorizationActionEvidence],
    evidence: RollbackAuthorizationActionEvidence,
) -> None:
    if not actions:
        if evidence.sequence_index != 0 or evidence.previous_action_id is not None:
            raise CandidateRollbackAuthorizationManifestError("P8Z_JOURNAL_CHAIN_BROKEN")
        return
    last = actions[-1]
    if (
        evidence.sequence_index != last.sequence_index + 1
        or evidence.previous_action_id != last.action_id
    ):
        raise CandidateRollbackAuthorizationManifestError("P8Z_JOURNAL_CHAIN_BROKEN")
    if (
        evidence.candidate_id != last.candidate_id
        or evidence.candidate_fingerprint != last.candidate_fingerprint
    ):
        raise CandidateRollbackAuthorizationManifestError("P8Z_JOURNAL_CANDIDATE_MISMATCH")

    state = derive_rollback_authorization_state(actions)
    if state.lifecycle in TERMINAL_LIFECYCLES:
        raise CandidateRollbackAuthorizationManifestError("P8Z_AUTHORIZATION_CLOSED")
    if evidence.operator_action.action is RollbackAuthorizationAction.APPROVE:
        if state.lifecycle is RollbackAuthorizationLifecycle.AUTHORIZED:
            raise CandidateRollbackAuthorizationManifestError("P8Z_ALREADY_AUTHORIZED")
        if evidence.operator_action.operator_name in state.approver_names:
            raise CandidateRollbackAuthorizationManifestError("P8Z_DUPLICATE_APPROVER")
