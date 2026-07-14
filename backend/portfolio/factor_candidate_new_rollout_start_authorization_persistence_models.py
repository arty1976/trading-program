"""P9P persistence models for P9M NSAE evidence and NSAA journal replay."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    derive_new_rollout_start_authorization_state,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    DEFAULT_APPROVAL_TTL_HOURS,
    NEW_ROLLOUT_START_FALSE_FLAG_KEYS,
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationActionEvidence,
    NewRolloutStartAuthorizationEvidence,
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)


NEW_ROLLOUT_START_AUTHORIZATION_PERSISTENCE_SCHEMA_VERSION = "p9p.v1"

REVOKING_ACTIONS = (
    NewRolloutStartAuthorizationAction.REJECT,
    NewRolloutStartAuthorizationAction.WITHDRAW,
)

EXTRA_FALSE_FLAG_KEYS = (
    "reset_applied",
    "virtual_execution_allowed",
    "order_submission_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "paper_order_allowed",
    "oms_draft_allowed",
)

P9P_FALSE_FLAG_KEYS = tuple(
    dict.fromkeys((*NEW_ROLLOUT_START_FALSE_FLAG_KEYS, *EXTRA_FALSE_FLAG_KEYS))
)


class NewRolloutStartAuthorizationPersistenceStatus(StrEnum):
    AUTHORIZATION_ACTIVE = "AUTHORIZATION_ACTIVE"
    AUTHORIZATION_REVOKED = "AUTHORIZATION_REVOKED"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_NOT_GRANTED = "AUTHORIZATION_NOT_GRANTED"


class NewRolloutStartAuthorizationSnapshot(BaseModel):
    """Where one persisted NSAE snapshot sits inside the stored NSAA journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_prefix_length: int = Field(ge=0)
    snapshot_action_count: int = Field(ge=0)
    total_action_count: int = Field(ge=0)
    post_evidence_action_count: int = Field(ge=0)
    revoked_after_evidence: bool = False
    revoking_action_id: str | None = Field(default=None, pattern=r"^NSAA-[0-9a-f]{24}$")
    revoking_operator_name: str | None = Field(default=None, max_length=120)
    revoking_action_type: NewRolloutStartAuthorizationAction | None = None
    revoking_action_timestamp: datetime | None = None

    @property
    def evidence_action_count(self) -> int:
        return self.snapshot_prefix_length


class NewRolloutStartAuthorizationConsumptionAudit(BaseModel):
    """Read-derived audit of whether P9N/P9O consumed the authorization."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    consumed_by_arm_dry_run_apply: bool = False
    consumed_apply_id: str | None = Field(default=None, pattern=r"^ADTE-[0-9a-f]{24}$")
    consumed_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    consumed_at: datetime | None = None
    p9o_status: str | None = None
    authorization_valid_at_apply: bool = False
    authorization_expired_before_apply: bool = False
    authorization_expired_after_apply: bool = False
    authorization_revoked_before_apply: bool = False
    authorization_revoked_after_apply: bool = False
    applier_was_authorized_approver: bool = False
    apply_authorization_fingerprint_match: bool = False
    apply_replay_clean: bool = False
    invalid_reason: str | None = None


class NewRolloutStartAuthorizationPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    action_row_count: int = Field(ge=0)
    appended_action_count: int = Field(ge=0)
    activation_lineage_row_count: int = Field(ge=0)
    snapshot_prefix_length: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredNewRolloutStartAuthorization(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: NewRolloutStartAuthorizationEvidence
    actions: list[NewRolloutStartAuthorizationActionEvidence] = Field(
        default_factory=list
    )
    activation_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    snapshot: NewRolloutStartAuthorizationSnapshot
    evidence_status: NewRolloutStartAuthorizationPersistenceStatus
    persisted_at: datetime
    readiness_current_status: str | None = None
    consumption: NewRolloutStartAuthorizationConsumptionAudit = Field(
        default_factory=NewRolloutStartAuthorizationConsumptionAudit
    )

    @property
    def post_evidence_actions(self) -> list[NewRolloutStartAuthorizationActionEvidence]:
        return self.actions[self.snapshot.snapshot_prefix_length :]


def _snapshot_key(state) -> tuple:
    return (
        state.lifecycle.value,
        state.readiness_id,
        state.readiness_fingerprint,
        tuple(sorted(set(state.approver_names))),
        state.first_approved_at,
        state.rejected_by,
        state.withdrawn_by,
    )


def _evidence_key(evidence: NewRolloutStartAuthorizationEvidence) -> tuple:
    return (
        evidence.lifecycle.value,
        evidence.readiness_id,
        evidence.readiness_fingerprint,
        tuple(evidence.approver_ids),
        evidence.first_approved_at,
        evidence.rejected_by,
        evidence.withdrawn_by,
    )


def snapshot_prefix_length(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
    evidence: NewRolloutStartAuthorizationEvidence,
) -> int | None:
    """Shortest NSAA prefix whose replayed state reproduces the NSAE evidence."""

    if (
        not actions
        and evidence.lifecycle.value == "PENDING"
        and evidence.approval_count == 0
        and evidence.first_approved_at is None
        and evidence.rejected_by is None
        and evidence.withdrawn_by is None
    ):
        return 0

    target = _evidence_key(evidence)
    for length in range(len(actions) + 1):
        state = derive_new_rollout_start_authorization_state(actions[:length])
        if _snapshot_key(state) == target:
            return length
    return None


def build_snapshot(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
    snapshot_prefix: int,
) -> NewRolloutStartAuthorizationSnapshot:
    post = actions[snapshot_prefix:]
    revoking = next(
        (action for action in post if action.operator_action.action in REVOKING_ACTIONS),
        None,
    )
    return NewRolloutStartAuthorizationSnapshot(
        snapshot_prefix_length=snapshot_prefix,
        snapshot_action_count=snapshot_prefix,
        total_action_count=len(actions),
        post_evidence_action_count=len(post),
        revoked_after_evidence=revoking is not None,
        revoking_action_id=revoking.action_id if revoking else None,
        revoking_operator_name=(
            revoking.operator_action.operator_name if revoking else None
        ),
        revoking_action_type=revoking.operator_action.action if revoking else None,
        revoking_action_timestamp=(
            revoking.operator_action.recorded_at if revoking else None
        ),
    )


def revocation_around_apply(
    actions: list[NewRolloutStartAuthorizationActionEvidence],
    *,
    applied_at: datetime,
) -> tuple[bool, bool]:
    before = False
    after = False
    for action in actions:
        if action.operator_action.action not in REVOKING_ACTIONS:
            continue
        if action.operator_action.recorded_at <= applied_at:
            before = True
        else:
            after = True
    return before, after


def new_rollout_start_authorization_columns(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> dict[str, Any]:
    return {
        "authorization_id": evidence.authorization_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "lifecycle": evidence.lifecycle.value,
        "readiness_id": evidence.readiness_id,
        "readiness_fingerprint": evidence.readiness_fingerprint,
        "reset_close_id": evidence.reset_close_id,
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "reset_transition_id": evidence.reset_transition_id,
        "confirm_transition_id": evidence.confirm_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "proposed_action": evidence.proposed_action,
        "proposed_from_state": evidence.proposed_from_state,
        "proposed_to_state": evidence.proposed_to_state,
        "approval_count": evidence.approval_count,
        "required_approvals": evidence.required_approvals,
        "approver_ids": list(evidence.approver_ids),
        "rejected_by": evidence.rejected_by,
        "withdrawn_by": evidence.withdrawn_by,
        "readiness_verified": evidence.readiness_verified,
        "activation_binding_verified": evidence.activation_binding_verified,
        "lineage_verified": evidence.lineage_verified,
        "start_authorized": evidence.start_authorized,
        "output_fingerprint": evidence.output_fingerprint,
    }


def new_rollout_start_authorization_action_columns(
    action: NewRolloutStartAuthorizationActionEvidence,
    *,
    post_evidence: bool,
) -> dict[str, Any]:
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "readiness_id": action.readiness_id,
        "readiness_fingerprint": action.readiness_fingerprint,
        "action": action.operator_action.action.value,
        "operator_name": action.operator_action.operator_name,
        "reason": action.operator_action.reason,
        "recorded_at": action.operator_action.recorded_at,
        "action_fingerprint": action.output_fingerprint,
        "post_evidence": post_evidence,
    }


def new_rollout_start_authorization_lineage_columns(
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
        "source_gate_fingerprint": transition.source_gate_fingerprint,
        "adoption_id": transition.adoption_id,
        "policy_fingerprint": transition.policy_fingerprint,
        "transition_fingerprint": transition.output_fingerprint,
    }


def new_rollout_start_authorization_storage_payload(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def new_rollout_start_authorization_from_storage_payload(
    payload: dict[str, Any],
) -> NewRolloutStartAuthorizationEvidence:
    return NewRolloutStartAuthorizationEvidence.model_validate(_jsonable(dict(payload)))


def new_rollout_start_authorization_action_from_storage_payload(
    payload: dict[str, Any],
) -> NewRolloutStartAuthorizationActionEvidence:
    return NewRolloutStartAuthorizationActionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def new_rollout_start_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def new_rollout_start_authorization_false_flags(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> dict[str, bool]:
    flags: dict[str, bool] = {}
    for key in P9P_FALSE_FLAG_KEYS:
        flags[key] = bool(getattr(evidence, key, False))
    return flags


def is_new_rollout_start_authorization_granted(
    evidence: NewRolloutStartAuthorizationEvidence,
) -> bool:
    return (
        evidence.status
        is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    )


def expected_expires_at(first_approved_at: datetime | None) -> datetime | None:
    if first_approved_at is None:
        return None
    return first_approved_at + timedelta(hours=DEFAULT_APPROVAL_TTL_HOURS)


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
