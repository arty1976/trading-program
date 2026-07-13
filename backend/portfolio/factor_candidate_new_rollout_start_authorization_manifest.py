"""Append-only hash-chained JSONL journal for P9M authorization actions."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_action_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    REQUIRED_APPROVAL_COUNT,
    TERMINAL_LIFECYCLES,
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationLifecycle,
)


class NewRolloutStartAuthorizationManifestError(RuntimeError):
    """Raised when the P9M journal is unsafe, corrupt, or chain-broken."""


class NewRolloutStartAuthorizationJournalState(BaseModel):
    """Derived (non-persisted) state of one P9M authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str | None = None
    readiness_fingerprint: str | None = None
    lifecycle: NewRolloutStartAuthorizationLifecycle
    action_count: int
    last_action_id: str | None = None
    approver_names: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    rollout_started: bool = False
    arm_dry_run_applied: bool = False
    ranking_replacement_blocked: bool = True
    order_path_blocked: bool = True


def _empty_state() -> NewRolloutStartAuthorizationJournalState:
    return NewRolloutStartAuthorizationJournalState(
        lifecycle=NewRolloutStartAuthorizationLifecycle.PENDING,
        action_count=0,
    )


def read_new_rollout_start_authorization_journal(
    path: str | Path,
) -> list[NewRolloutStartAuthorizationActionEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    actions: list[NewRolloutStartAuthorizationActionEvidence] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["new_rollout_start_authorization_action"]
            evidence = NewRolloutStartAuthorizationActionEvidence.model_validate(record)
        except Exception as exc:
            raise NewRolloutStartAuthorizationManifestError(
                "P9M_JOURNAL_CORRUPT"
            ) from exc
        try:
            assert_new_rollout_start_authorization_action_safe(evidence)
        except Exception as exc:
            raise NewRolloutStartAuthorizationManifestError(
                "P9M_JOURNAL_UNSAFE"
            ) from exc
        _assert_chain_link(actions, evidence)
        actions.append(evidence)
    return actions


def derive_new_rollout_start_authorization_state(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
) -> NewRolloutStartAuthorizationJournalState:
    if not actions:
        return _empty_state()
    approvers: list[str] = []
    first_approved_at: datetime | None = None
    last_approved_at: datetime | None = None
    rejected_by: str | None = None
    withdrawn_by: str | None = None
    for evidence in actions:
        operator = evidence.operator_action
        if operator.action is NewRolloutStartAuthorizationAction.APPROVE:
            approvers.append(operator.operator_name)
            if first_approved_at is None:
                first_approved_at = operator.recorded_at
            last_approved_at = operator.recorded_at
        elif operator.action is NewRolloutStartAuthorizationAction.REJECT:
            rejected_by = operator.operator_name
            break
        else:
            withdrawn_by = operator.operator_name
            break

    if rejected_by is not None:
        lifecycle = NewRolloutStartAuthorizationLifecycle.REJECTED
    elif withdrawn_by is not None:
        lifecycle = NewRolloutStartAuthorizationLifecycle.WITHDRAWN
    elif len(set(approvers)) >= REQUIRED_APPROVAL_COUNT:
        lifecycle = NewRolloutStartAuthorizationLifecycle.AUTHORIZED
    elif approvers:
        lifecycle = NewRolloutStartAuthorizationLifecycle.PARTIALLY_APPROVED
    else:
        lifecycle = NewRolloutStartAuthorizationLifecycle.PENDING

    last = actions[-1]
    return NewRolloutStartAuthorizationJournalState(
        readiness_id=last.readiness_id,
        readiness_fingerprint=last.readiness_fingerprint,
        lifecycle=lifecycle,
        action_count=len(actions),
        last_action_id=last.action_id,
        approver_names=approvers,
        first_approved_at=first_approved_at,
        last_approved_at=last_approved_at,
        rejected_by=rejected_by,
        withdrawn_by=withdrawn_by,
    )


def replay_new_rollout_start_authorization_journal(
    path: str | Path,
) -> NewRolloutStartAuthorizationJournalState:
    return derive_new_rollout_start_authorization_state(
        read_new_rollout_start_authorization_journal(path)
    )


def append_new_rollout_start_authorization_action(
    path: str | Path,
    evidence: NewRolloutStartAuthorizationActionEvidence,
) -> Path:
    try:
        assert_new_rollout_start_authorization_action_safe(evidence)
    except Exception as exc:
        raise NewRolloutStartAuthorizationManifestError("P9M_JOURNAL_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    actions = read_new_rollout_start_authorization_journal(target)
    for existing in actions:
        if existing.action_id != evidence.action_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise NewRolloutStartAuthorizationManifestError(
                "P9M_JOURNAL_IDEMPOTENCY_CONFLICT"
            )
        return target
    _assert_chain_link(actions, evidence)
    from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
        export_new_rollout_start_authorization_action_json,
    )

    entry = export_new_rollout_start_authorization_action_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target


def _assert_chain_link(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
    evidence: NewRolloutStartAuthorizationActionEvidence,
) -> None:
    if not actions:
        if evidence.sequence_index != 0 or evidence.previous_action_id is not None:
            raise NewRolloutStartAuthorizationManifestError("P9M_JOURNAL_CHAIN_BROKEN")
        return
    last = actions[-1]
    if (
        evidence.readiness_id != last.readiness_id
        or evidence.readiness_fingerprint != last.readiness_fingerprint
    ):
        raise NewRolloutStartAuthorizationManifestError("P9M_JOURNAL_READINESS_MISMATCH")
    if (
        evidence.sequence_index != last.sequence_index + 1
        or evidence.previous_action_id != last.action_id
    ):
        raise NewRolloutStartAuthorizationManifestError("P9M_JOURNAL_CHAIN_BROKEN")

    state = derive_new_rollout_start_authorization_state(actions)
    if state.lifecycle in TERMINAL_LIFECYCLES:
        raise NewRolloutStartAuthorizationManifestError("P9M_AUTHORIZATION_CLOSED")
    if evidence.operator_action.action is NewRolloutStartAuthorizationAction.APPROVE:
        if state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED:
            raise NewRolloutStartAuthorizationManifestError("P9M_ALREADY_AUTHORIZED")
        if evidence.operator_action.operator_name in state.approver_names:
            raise NewRolloutStartAuthorizationManifestError("P9M_DUPLICATE_APPROVER")
    if (
        state.lifecycle is NewRolloutStartAuthorizationLifecycle.AUTHORIZED
        and evidence.operator_action.action is NewRolloutStartAuthorizationAction.REJECT
    ):
        raise NewRolloutStartAuthorizationManifestError(
            "P9M_REJECT_AFTER_AUTHORIZATION_FORBIDDEN"
        )
