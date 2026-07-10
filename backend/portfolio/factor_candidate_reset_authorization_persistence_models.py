"""P9K persistence models for P9H RESET authorization evidence and journal.

P9K persists P9H ``ResetAuthorizationEvidence`` (``RSAE-``) together with:

* the P9H ``RSAA`` authorization action journal, and
* the P8U ``CRAT`` lineage whose P9D CONFIRM_ROLLBACK head is authorized for RESET.

The evidence is a snapshot of the journal. Later WITHDRAW / REJECT rows may be
appended after the evidence was cut; P9K stores those action rows and derives the
revocation facts at read time rather than denormalizing them on the authorization row.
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
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    derive_reset_authorization_state,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    RESET_FALSE_FLAG_KEYS,
    ResetAuthorizationAction,
    ResetAuthorizationActionEvidence,
    ResetAuthorizationEvidence,
    ResetAuthorizationStatus,
)


RESET_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION = "p9k.v1"

REVOKING_ACTIONS = (
    ResetAuthorizationAction.REJECT,
    ResetAuthorizationAction.WITHDRAW,
)


class ResetAuthorizationPersistenceStatus(StrEnum):
    AUTHORIZATION_ACTIVE = "AUTHORIZATION_ACTIVE"
    AUTHORIZATION_REVOKED = "AUTHORIZATION_REVOKED"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_NOT_GRANTED = "AUTHORIZATION_NOT_GRANTED"


class ResetAuthorizationSnapshot(BaseModel):
    """Where the persisted RSAE evidence sits inside its RSAA journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence_action_count: int = Field(ge=0)
    total_action_count: int = Field(ge=0)
    post_evidence_action_count: int = Field(ge=0)
    revoked_after_evidence: bool = False
    revoking_action_id: str | None = Field(default=None, pattern=r"^RSAA-[0-9a-f]{24}$")
    revoking_operator_name: str | None = Field(default=None, max_length=120)
    revoking_action: ResetAuthorizationAction | None = None


class ResetAuthorizationPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    action_row_count: int = Field(ge=0)
    appended_action_count: int = Field(ge=0)
    activation_lineage_row_count: int = Field(ge=0)
    evidence_action_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredResetAuthorization(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ResetAuthorizationEvidence
    actions: list[ResetAuthorizationActionEvidence] = Field(default_factory=list)
    activation_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    snapshot: ResetAuthorizationSnapshot
    evidence_status: ResetAuthorizationPersistenceStatus
    persisted_at: datetime

    @property
    def post_evidence_actions(self) -> list[ResetAuthorizationActionEvidence]:
        return self.actions[self.snapshot.evidence_action_count :]


def _snapshot_key(state) -> tuple:
    return (
        state.lifecycle.value,
        tuple(sorted(set(state.approver_names))),
        state.first_approved_at,
        state.rejected_by,
        state.withdrawn_by,
    )


def _evidence_key(evidence: ResetAuthorizationEvidence) -> tuple:
    return (
        evidence.lifecycle.value,
        tuple(evidence.approver_ids),
        evidence.first_approved_at,
        evidence.rejected_by,
        evidence.withdrawn_by,
    )


def snapshot_prefix_length(
    actions: list[ResetAuthorizationActionEvidence],
    evidence: ResetAuthorizationEvidence,
) -> int | None:
    """Shortest journal prefix whose replayed state reproduces the RSAE evidence."""

    target = _evidence_key(evidence)
    for length in range(len(actions) + 1):
        state = derive_reset_authorization_state(actions[:length])
        if _snapshot_key(state) == target:
            return length
    return None


def build_snapshot(
    actions: list[ResetAuthorizationActionEvidence],
    evidence_action_count: int,
) -> ResetAuthorizationSnapshot:
    post = actions[evidence_action_count:]
    revoking = next(
        (action for action in post if action.operator_action.action in REVOKING_ACTIONS),
        None,
    )
    return ResetAuthorizationSnapshot(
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


def reset_authorization_columns(evidence: ResetAuthorizationEvidence) -> dict[str, Any]:
    return {
        "authorization_id": evidence.authorization_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "lifecycle": evidence.lifecycle.value,
        "close_apply_id": evidence.close_apply_id,
        "close_fingerprint": evidence.close_fingerprint,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "source_activation_transition_id": evidence.source_activation_transition_id,
        "current_activation_transition_id": evidence.current_activation_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "proposed_action": evidence.proposed_action,
        "from_state": evidence.from_state,
        "to_state": evidence.to_state,
        "approval_count": evidence.approval_count,
        "required_approvals": evidence.required_approvals,
        "rejected_by": evidence.rejected_by,
        "withdrawn_by": evidence.withdrawn_by,
        "activation_binding_verified": evidence.activation_binding_verified,
        "chain_close_verified": evidence.chain_close_verified,
        "reset_authorized": evidence.reset_authorized,
        "output_fingerprint": evidence.output_fingerprint,
    }


def reset_authorization_action_columns(
    action: ResetAuthorizationActionEvidence,
    *,
    post_evidence: bool,
) -> dict[str, Any]:
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "close_apply_id": action.close_apply_id,
        "close_fingerprint": action.close_fingerprint,
        "action": action.operator_action.action.value,
        "operator_name": action.operator_action.operator_name,
        "reason": action.operator_action.reason,
        "recorded_at": action.operator_action.recorded_at,
        "action_fingerprint": action.output_fingerprint,
        "post_evidence": post_evidence,
    }


def reset_authorization_lineage_columns(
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


def reset_authorization_storage_payload(
    evidence: ResetAuthorizationEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def reset_authorization_from_storage_payload(
    payload: dict[str, Any],
) -> ResetAuthorizationEvidence:
    return ResetAuthorizationEvidence.model_validate(_jsonable(dict(payload)))


def reset_authorization_action_from_storage_payload(
    payload: dict[str, Any],
) -> ResetAuthorizationActionEvidence:
    return ResetAuthorizationActionEvidence.model_validate(_jsonable(dict(payload)))


def reset_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def reset_authorization_false_flags(
    evidence: ResetAuthorizationEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in RESET_FALSE_FLAG_KEYS}


def is_reset_authorization_granted(evidence: ResetAuthorizationEvidence) -> bool:
    return evidence.status is ResetAuthorizationStatus.RESET_AUTHORIZED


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
