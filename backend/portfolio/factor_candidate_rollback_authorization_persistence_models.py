"""P9F persistence models for P8Z rollback-authorization evidence and journal.

P9F persists the P8Z ``RequestRollbackAuthorizationEvidence`` (``RRAE-``) to an
append-only store together with two lineages:

* the P8Z ``RBAA`` authorization action journal (APPROVE / REJECT / WITHDRAW), and
* the P8U ``CRAT`` transition chain the authorization was bound to.

The evidence is a *snapshot*: the journal may have grown after it was generated.
``snapshot_prefix_length`` finds the shortest journal prefix whose replayed state
reproduces the evidence exactly. That both proves the evidence really is a
snapshot of this journal and identifies the **post-evidence** actions -- the later
WITHDRAW / REJECT that P9A would have caught at apply time but that were never
otherwise auditable.

Nothing here applies a P8U ``REQUEST_ROLLBACK`` transition, executes a rollback, or
replaces the production P5C candidate ranking.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    derive_rollback_authorization_state,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
    RollbackAuthorizationAction,
    RollbackAuthorizationActionEvidence,
    RollbackAuthorizationStatus,
)


ROLLBACK_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION = "p9f.v1"

# Journal actions that revoke an already-granted authorization.
REVOKING_ACTIONS = (
    RollbackAuthorizationAction.REJECT,
    RollbackAuthorizationAction.WITHDRAW,
)


class RollbackAuthorizationPersistenceStatus(StrEnum):
    AUTHORIZATION_ACTIVE = "AUTHORIZATION_ACTIVE"
    AUTHORIZATION_REVOKED = "AUTHORIZATION_REVOKED"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_NOT_GRANTED = "AUTHORIZATION_NOT_GRANTED"


class RollbackAuthorizationSnapshot(BaseModel):
    """Where the persisted evidence sits inside its journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_action_count: int = Field(ge=0)
    total_action_count: int = Field(ge=0)
    post_evidence_action_count: int = Field(ge=0)
    revoked_after_evidence: bool = False
    revoking_action_id: str | None = Field(default=None, pattern=r"^RBAA-[0-9a-f]{24}$")
    revoking_operator_name: str | None = Field(default=None, max_length=120)
    revoking_action: RollbackAuthorizationAction | None = None


class RollbackAuthorizationPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    action_row_count: int = Field(ge=0)
    appended_action_count: int = Field(ge=0)
    activation_lineage_row_count: int = Field(ge=0)
    evidence_action_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredRollbackAuthorization(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: RequestRollbackAuthorizationEvidence
    actions: list[RollbackAuthorizationActionEvidence] = Field(default_factory=list)
    activation_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    snapshot: RollbackAuthorizationSnapshot
    evidence_status: RollbackAuthorizationPersistenceStatus
    persisted_at: datetime

    @property
    def post_evidence_actions(self) -> list[RollbackAuthorizationActionEvidence]:
        return self.actions[self.snapshot.evidence_action_count :]


# ---------------------------------------------------------------------------
# Snapshot reconstruction
# ---------------------------------------------------------------------------

def _snapshot_key(state) -> tuple:
    return (
        state.lifecycle.value,
        tuple(sorted(set(state.approver_names))),
        state.rejected_by,
        state.withdrawn_by,
    )


def _evidence_key(evidence: RequestRollbackAuthorizationEvidence) -> tuple:
    return (
        evidence.lifecycle.value,
        tuple(evidence.approver_names),
        evidence.rejected_by,
        evidence.withdrawn_by,
    )


def snapshot_prefix_length(
    actions: list[RollbackAuthorizationActionEvidence],
    evidence: RequestRollbackAuthorizationEvidence,
) -> int | None:
    """Shortest journal prefix whose replayed state reproduces the evidence.

    Returns ``None`` when no prefix matches -- the evidence is not a snapshot of
    this journal and must be rejected.
    """
    target = _evidence_key(evidence)
    for length in range(len(actions) + 1):
        state = derive_rollback_authorization_state(actions[:length])
        if _snapshot_key(state) == target:
            return length
    return None


def build_snapshot(
    actions: list[RollbackAuthorizationActionEvidence],
    evidence_action_count: int,
) -> RollbackAuthorizationSnapshot:
    post = actions[evidence_action_count:]
    revoking = next(
        (a for a in post if a.operator_action.action in REVOKING_ACTIONS), None
    )
    return RollbackAuthorizationSnapshot(
        evidence_action_count=evidence_action_count,
        total_action_count=len(actions),
        post_evidence_action_count=len(post),
        revoked_after_evidence=revoking is not None,
        revoking_action_id=revoking.action_id if revoking else None,
        revoking_operator_name=(
            revoking.operator_action.operator_name if revoking else None
        ),
        revoking_action=revoking.operator_action.action if revoking else None,
    )


# ---------------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------------

def rollback_authorization_columns(
    evidence: RequestRollbackAuthorizationEvidence,
) -> dict[str, Any]:
    return {
        "authorization_id": evidence.authorization_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "lifecycle": evidence.lifecycle.value,
        "candidate_id": evidence.candidate_id,
        "candidate_fingerprint": evidence.candidate_fingerprint,
        "summary_id": evidence.summary_id,
        "activation_transition_id": evidence.activation_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "activation_state": evidence.activation_state.value,
        "activation_output_mode": evidence.activation_output_mode.value,
        "activation_binding_verified": evidence.activation_binding_verified,
        "approval_count": evidence.approval_count,
        "required_approval_count": evidence.required_approval_count,
        "rejected_by": evidence.rejected_by,
        "withdrawn_by": evidence.withdrawn_by,
        "output_fingerprint": evidence.output_fingerprint,
    }


def rollback_authorization_action_columns(
    action: RollbackAuthorizationActionEvidence,
    *,
    post_evidence: bool,
) -> dict[str, Any]:
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "candidate_id": action.candidate_id,
        "candidate_fingerprint": action.candidate_fingerprint,
        "action": action.operator_action.action.value,
        "operator_name": action.operator_action.operator_name,
        "reason": action.operator_action.reason,
        "recorded_at": action.operator_action.recorded_at,
        "action_fingerprint": action.output_fingerprint,
        "post_evidence": post_evidence,
    }


def rollback_authorization_lineage_columns(
    transition: RankingRolloutActivationTransitionEvidence,
) -> dict[str, Any]:
    return {
        "sequence_index": transition.sequence_index,
        "transition_id": transition.transition_id,
        "previous_transition_id": transition.previous_transition_id,
        "action": transition.action.value,
        "from_state": transition.from_state.value,
        "to_state": transition.to_state.value,
        "output_mode": transition.output_mode.value,
        "source_gate_id": transition.source_gate_id,
        "adoption_id": transition.adoption_id,
        "transition_fingerprint": transition.output_fingerprint,
    }


def rollback_authorization_storage_payload(
    evidence: RequestRollbackAuthorizationEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def rollback_authorization_from_storage_payload(
    payload: dict[str, Any],
) -> RequestRollbackAuthorizationEvidence:
    return RequestRollbackAuthorizationEvidence.model_validate(_jsonable(dict(payload)))


def rollback_authorization_action_from_storage_payload(
    payload: dict[str, Any],
) -> RollbackAuthorizationActionEvidence:
    return RollbackAuthorizationActionEvidence.model_validate(_jsonable(dict(payload)))


def rollback_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


# P8Z authorization evidence pins 25 no-execution flags to false. Unlike P9B/P9E,
# ``transition_applied`` IS one of them: P8Z is a gate, never an apply.
_FALSE_FLAG_KEYS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "kis_path_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "rollback_execution_allowed",
    "transition_applied",
    "rollback_executed",
)


def rollback_authorization_false_flags(
    evidence: RequestRollbackAuthorizationEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def is_authorization_granted(evidence: RequestRollbackAuthorizationEvidence) -> bool:
    return evidence.status is RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
