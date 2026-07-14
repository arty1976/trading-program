"""P9O persistence and review models for P9N ARM_DRY_RUN apply evidence.

P9O persists the P9N ``ArmDryRunTransitionApplyEvidence`` (``ADTE-``) with the
P8U ``CRAT`` transition lineage and the P9M ``NSAA`` authorization lineage used
to authorize the apply. It is audit-only: it never calls the P8U machine, never
appends any journal, never starts rollout/shadow, and never touches external
execution paths.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_arm_dry_run_transition_models import (
    ArmDryRunTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationActionEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationTransitionEvidence,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)


ARM_DRY_RUN_TRANSITION_PERSISTENCE_SCHEMA_VERSION = "p9o.v1"


class ArmDryRunTransitionReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ArmDryRunTransitionPersistenceStatus(StrEnum):
    ARM_DRY_RUN_TRANSITION_CLOSED = "ARM_DRY_RUN_TRANSITION_CLOSED"
    ARM_DRY_RUN_CLOSE_BLOCKED = "ARM_DRY_RUN_CLOSE_BLOCKED"
    ARM_DRY_RUN_CLOSE_DISPUTED = "ARM_DRY_RUN_CLOSE_DISPUTED"


class ArmDryRunTransitionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^ADTR-[0-9a-f]{24}$")
    schema_version: str = ARM_DRY_RUN_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: ArmDryRunTransitionReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "ArmDryRunTransitionReview":
        expected = "ADTR-" + arm_dry_run_transition_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("ARM_DRY_RUN transition review ID mismatch")
        return self


class ArmDryRunTransitionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    transition_lineage_row_count: int = Field(ge=0)
    authorization_lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredArmDryRunTransitionApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ArmDryRunTransitionApplyEvidence
    transition_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    authorization_lineage: list[NewRolloutStartAuthorizationActionEvidence] = Field(
        default_factory=list
    )
    source_gate: CandidateRankingRolloutGateEvidence | None = None
    reviews: list[ArmDryRunTransitionReview] = Field(default_factory=list)
    evidence_status: ArmDryRunTransitionPersistenceStatus
    persisted_at: datetime
    readiness_current_status: NewRolloutReadinessStatus | None = None
    authorization_action_count: int = Field(ge=0)
    authorization_revoked_after_apply: bool = False
    revoking_action_id: str | None = None
    revoking_action_type: str | None = None


ARM_DRY_RUN_CARRY_THROUGH_KEYS = (
    "authorization_id",  # P9M NSAE
    "readiness_id",  # P9L NRRE
    "reset_apply_id",  # P9J/P9I RSTE
    "reset_authorization_id",  # P9K/P9H RSAE
    "rollback_close_id",  # P9E/P9D CTAE
    "confirm_authorization_id",  # P9C CFAE
    "confirm_candidate_id",  # P9B CRCC
    "rollback_apply_id",  # P9A RTAE
    "request_authorization_id",  # P8Z RRAE
    "monitoring_candidate_id",  # P8Y DMRC
    "summary_id",  # P8X CDMS
    "source_reset_transition_id",  # P9I RESET CRAT
    "source_confirm_transition_id",  # P9D CONFIRM_ROLLBACK CRAT
    "adoption_id",  # P8U/P8T FSA
)


def arm_dry_run_transition_carry_through(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> dict[str, str | None]:
    payload = {key: getattr(evidence, key) for key in ARM_DRY_RUN_CARRY_THROUGH_KEYS}
    payload["source_gate_id"] = evidence.source_gate_id
    return payload


def arm_dry_run_transition_apply_columns(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "readiness_id": evidence.readiness_id,
        "readiness_fingerprint": evidence.readiness_fingerprint,
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "source_reset_transition_id": evidence.source_reset_transition_id,
        "source_confirm_transition_id": evidence.source_confirm_transition_id,
        "observed_pre_apply_head": evidence.observed_pre_apply_head,
        "applied_transition_id": evidence.applied_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "applier_operator_name": evidence.applier_operator_name,
        "approver_ids": list(evidence.approver_ids),
        "observed_pre_apply_state": evidence.observed_pre_apply_state.value,
        "observed_pre_apply_output_mode": evidence.observed_pre_apply_output_mode.value,
        "resulting_activation_state": (
            evidence.resulting_activation_state.value
            if evidence.resulting_activation_state
            else None
        ),
        "resulting_output_mode": (
            evidence.resulting_output_mode.value
            if evidence.resulting_output_mode
            else None
        ),
        "proposed_action": evidence.proposed_action,
        "proposed_from_state": evidence.proposed_from_state,
        "proposed_to_state": evidence.proposed_to_state,
        "authorization_still_authorized": evidence.authorization_still_authorized,
        "authorization_within_ttl": evidence.authorization_within_ttl,
        "authorization_journal_replay_verified": (
            evidence.authorization_journal_replay_verified
        ),
        "readiness_verified": evidence.readiness_verified,
        "activation_binding_verified": evidence.activation_binding_verified,
        "lineage_verified": evidence.lineage_verified,
        "source_state_ok": evidence.source_state_ok,
        "head_is_reset": evidence.head_is_reset,
        "previous_is_confirm_rollback": evidence.previous_is_confirm_rollback,
        "source_gate_verified": evidence.source_gate_verified,
        "applier_is_approver": evidence.applier_is_approver,
        "transition_applied": evidence.transition_applied,
        "arm_dry_run_applied": evidence.arm_dry_run_applied,
        "dry_run_armed": evidence.dry_run_armed,
        "output_fingerprint": evidence.output_fingerprint,
    }


def arm_dry_run_transition_lineage_columns(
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


def arm_dry_run_authorization_lineage_columns(
    action: NewRolloutStartAuthorizationActionEvidence,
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
    }


def arm_dry_run_transition_storage_payload(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def arm_dry_run_transition_from_storage_payload(
    payload: dict[str, Any],
) -> ArmDryRunTransitionApplyEvidence:
    return ArmDryRunTransitionApplyEvidence.model_validate(_jsonable(dict(payload)))


def arm_dry_run_transition_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def arm_dry_run_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> NewRolloutStartAuthorizationActionEvidence:
    return NewRolloutStartAuthorizationActionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def arm_dry_run_source_gate_from_storage_payload(
    payload: dict[str, Any] | None,
) -> CandidateRankingRolloutGateEvidence | None:
    if payload is None:
        return None
    return CandidateRankingRolloutGateEvidence.model_validate(_jsonable(dict(payload)))


_FALSE_FLAG_KEYS = (
    "rollout_started",
    "shadow_activated",
    "activation_applied",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
    "rollback_executed",
    "rollback_execution_allowed",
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


def arm_dry_run_transition_false_flags(
    evidence: ArmDryRunTransitionApplyEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def authorization_revocation_after_apply(
    evidence: ArmDryRunTransitionApplyEvidence,
    lineage: list[NewRolloutStartAuthorizationActionEvidence],
) -> tuple[bool, str | None, str | None]:
    cutoff = evidence.applied_at or evidence.evaluated_at
    for action in lineage:
        operator = action.operator_action
        if operator.recorded_at <= cutoff:
            continue
        if operator.action.value in {"REJECT", "WITHDRAW"}:
            return True, action.action_id, operator.action.value
    return False, None, None


def arm_dry_run_transition_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", ARM_DRY_RUN_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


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
