"""P9T persistence and review models for P9S ACTIVATE_SHADOW apply evidence.

P9T persists the P9S ``ShadowActivationTransitionApplyEvidence`` (``SATE-``) together
with the P8U ``CRAT`` transition lineage (mixed ``p8u.v1`` / ``p8u.v2``), the P9R
``SHAA`` authorization lineage, and one immutable single-operator governance proof.

It is audit-only: it never calls the P8U machine, never appends any journal, never
starts capture, and never touches external execution paths.

The four narrow apply facts are facts *at P9S apply time*. Whether shadow is
currently active is derived separately from the live P8U journal at read time.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
    SingleOperatorTwoStepActivationProof,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    ShadowActivationAuthorizationAction,
    ShadowActivationAuthorizationActionType,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
)


SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION = "p9t.v1"

TERMINAL_AUTHORIZATION_ACTIONS = (
    ShadowActivationAuthorizationActionType.REJECT,
    ShadowActivationAuthorizationActionType.WITHDRAW,
)


class ShadowActivationTransitionReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ShadowActivationTransitionPersistenceStatus(StrEnum):
    SHADOW_ACTIVATION_TRANSITION_CLOSED = "SHADOW_ACTIVATION_TRANSITION_CLOSED"
    SHADOW_ACTIVATION_CLOSE_BLOCKED = "SHADOW_ACTIVATION_CLOSE_BLOCKED"
    SHADOW_ACTIVATION_CLOSE_DISPUTED = "SHADOW_ACTIVATION_CLOSE_DISPUTED"


class ShadowActivationTransitionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^SATR-[0-9a-f]{24}$")
    schema_version: str = SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION
    apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    reviewer_principal_id: str = Field(min_length=1, max_length=120)
    decision: ShadowActivationTransitionReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("reviewer_principal_id", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("reviewer_principal_id and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "ShadowActivationTransitionReview":
        expected = (
            "SATR-" + shadow_activation_transition_review_fingerprint(self)[:24]
        )
        if self.review_id != expected:
            raise ValueError("shadow activation transition review ID mismatch")
        return self


class ShadowActivationTransitionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    transition_lineage_row_count: int = Field(ge=0)
    authorization_lineage_row_count: int = Field(ge=0)
    governance_proof_stored: bool
    stored: bool
    idempotent: bool


class AuthorizationSnapshotFacts(BaseModel):
    """Read-derived SHAA facts. Post-apply activity is never an immutable column."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_prefix_length: int = Field(ge=0)
    snapshot_action_count: int = Field(ge=0)
    total_action_count: int = Field(ge=0)
    post_apply_action_count: int = Field(ge=0)
    revoked_after_apply: bool = False
    revoking_action_id: str | None = None
    revoking_action_type: str | None = None
    revoking_action_recorded_at: datetime | None = None
    authorization_expired_after_apply: bool = False


class LiveActivationObservation(BaseModel):
    """Current live P8U facts, derived at read time and never persisted as facts."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    live_lineage_supplied: bool = False
    current_activation_state: RankingRolloutActivationState | None = None
    current_output_mode: RankingRolloutOutputMode | None = None
    current_activation_head: str | None = None
    applied_transition_is_current_head: bool = False
    shadow_currently_active: bool = False
    live_lineage_descends_from_applied_transition: bool = False
    live_fork_detected: bool = False


def unknown_live_activation() -> LiveActivationObservation:
    return LiveActivationObservation()


class StoredShadowActivationTransitionApply(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ShadowActivationTransitionApplyEvidence
    transition_lineage: list[RankingRolloutActivationTransitionEvidence] = Field(
        default_factory=list
    )
    authorization_lineage: list[ShadowActivationAuthorizationAction] = Field(
        default_factory=list
    )
    governance_proof: SingleOperatorTwoStepActivationProof | None = None
    source_gate: CandidateRankingRolloutGateEvidence | None = None
    reviews: list[ShadowActivationTransitionReview] = Field(default_factory=list)
    evidence_status: ShadowActivationTransitionPersistenceStatus
    persisted_at: datetime
    readiness_current_status: ShadowActivationReadinessStatus | None = None
    authorization: AuthorizationSnapshotFacts
    live: LiveActivationObservation = Field(default_factory=unknown_live_activation)


SHADOW_ACTIVATION_CARRY_THROUGH_KEYS = (
    "authorization_id",  # P9R SHAE
    "readiness_id",  # P9Q SARE
    "designated_operator_principal_id",
    "apply_operator_principal_id",
    "source_arm_dry_run_transition_id",  # P9N ARM_DRY_RUN CRAT
    "source_reset_transition_id",  # P9I RESET CRAT
    "adoption_id",  # P8S FSA
    "source_gate_id",  # P8T CRRG
)

_FALSE_FLAG_KEYS = (
    "arm_dry_run_applied",
    "rollout_started",
    "dual_write_capture_started",
    "capture_execution_started",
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


def shadow_activation_transition_carry_through(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, str | None]:
    return {
        key: getattr(evidence, key) for key in SHADOW_ACTIVATION_CARRY_THROUGH_KEYS
    }


def shadow_activation_transition_apply_columns(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, Any]:
    return {
        "apply_id": evidence.apply_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "governance_mode": evidence.governance_mode.value,
        "required_real_operator_count": evidence.required_real_operator_count,
        "required_authorization_action_count": (
            evidence.required_authorization_action_count
        ),
        "co_operator_required": evidence.co_operator_required,
        "authorization_id": evidence.authorization_id,
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "initiate_action_id": evidence.initiate_action_id,
        "initiate_action_fingerprint": evidence.initiate_action_fingerprint,
        "confirm_action_id": evidence.confirm_action_id,
        "confirm_action_fingerprint": evidence.confirm_action_fingerprint,
        "designated_operator_principal_id": (
            evidence.designated_operator_principal_id
        ),
        "apply_operator_principal_id": evidence.apply_operator_principal_id,
        "apply_operator_display_name": evidence.apply_operator_display_name,
        "readiness_id": evidence.readiness_id,
        "readiness_fingerprint": evidence.readiness_fingerprint,
        "source_arm_dry_run_transition_id": evidence.source_arm_dry_run_transition_id,
        "source_reset_transition_id": evidence.source_reset_transition_id,
        "applied_transition_id": evidence.applied_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "policy_fingerprint": evidence.policy_fingerprint,
        "governance_proof_fingerprint": evidence.governance_proof_fingerprint,
        "cooldown_satisfied": evidence.cooldown_satisfied,
        "authorization_within_ttl": evidence.authorization_within_ttl,
        "authorization_journal_replay_verified": (
            evidence.authorization_journal_replay_verified
        ),
        "same_principal_verified": evidence.same_principal_verified,
        "authorization_still_authorized": evidence.authorization_still_authorized,
        "readiness_verified": evidence.readiness_verified,
        "activation_binding_verified": evidence.activation_binding_verified,
        "source_state_ok": evidence.source_state_ok,
        "head_is_arm_dry_run": evidence.head_is_arm_dry_run,
        "previous_is_reset": evidence.previous_is_reset,
        "source_gate_verified": evidence.source_gate_verified,
        "observed_pre_apply_state": evidence.observed_pre_apply_state.value,
        "observed_pre_apply_output_mode": evidence.observed_pre_apply_output_mode.value,
        "observed_pre_apply_head": evidence.observed_pre_apply_head,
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
        "transition_applied": evidence.transition_applied,
        "activate_shadow_applied": evidence.activate_shadow_applied,
        "shadow_activated": evidence.shadow_activated,
        "shadow_active": evidence.shadow_active,
        "output_fingerprint": evidence.output_fingerprint,
    }


def shadow_activation_transition_false_flags(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, bool]:
    """``arm_dry_run_applied`` is not a SATE field -- P9S never re-arms dry-run.

    It is pinned false structurally so the DB CHECK can still assert that persisting
    an ACTIVATE_SHADOW apply never records an ARM_DRY_RUN apply.
    """
    return {key: getattr(evidence, key, False) for key in _FALSE_FLAG_KEYS}


def shadow_activation_transition_lineage_columns(
    transition: RankingRolloutActivationTransitionEvidence,
) -> dict[str, Any]:
    proof = transition.governance_proof
    return {
        "sequence_index": transition.sequence_index,
        "transition_id": transition.transition_id,
        "schema_version": transition.schema_version,
        "previous_transition_id": transition.previous_transition_id,
        "action": transition.action.value,
        "from_state": transition.from_state.value,
        "to_state": transition.to_state.value,
        "output_mode": transition.output_mode.value,
        "source_gate_id": transition.source_gate_id,
        "source_gate_fingerprint": transition.source_gate_fingerprint,
        "adoption_id": transition.adoption_id,
        "policy_fingerprint": transition.policy_fingerprint,
        "governance_mode": (
            transition.governance_mode.value
            if transition.governance_mode is not None
            else None
        ),
        "governance_authorization_id": proof.authorization_id if proof else None,
        "governance_authorization_fingerprint": (
            proof.authorization_fingerprint if proof else None
        ),
        "acting_operator_principal_id": (
            transition.operator_action.operator_principal_id
        ),
        "initiate_action_id": proof.initiate_action_id if proof else None,
        "confirm_action_id": proof.confirm_action_id if proof else None,
        "governance_proof_fingerprint": proof.proof_fingerprint if proof else None,
        "has_co_operator": transition.co_operator_action is not None,
        "transition_fingerprint": transition.output_fingerprint,
    }


def shadow_activation_authorization_lineage_columns(
    action: ShadowActivationAuthorizationAction,
) -> dict[str, Any]:
    operator = action.operator_action
    binding = action.binding
    policy = action.governance_policy
    return {
        "sequence_index": action.sequence_index,
        "action_id": action.action_id,
        "previous_action_id": action.previous_action_id,
        "action": operator.action.value,
        "operator_principal_id": operator.operator_principal_id,
        "operator_display_name": operator.operator_display_name,
        "reason": operator.reason,
        "readiness_id": binding.readiness_id,
        "readiness_fingerprint": binding.readiness_fingerprint,
        "observed_activation_head": binding.observed_activation_head,
        "adoption_id": binding.adoption_id,
        "source_gate_id": binding.source_gate_id,
        "source_gate_fingerprint": binding.source_gate_fingerprint,
        "policy_fingerprint": binding.policy_fingerprint,
        "designated_operator_principal_id": policy.designated_operator_principal_id,
        "minimum_confirmation_delay_seconds": (
            policy.minimum_confirmation_delay_seconds
        ),
        "authorization_ttl_seconds": policy.authorization_ttl_seconds,
        "recorded_at": operator.recorded_at,
        "action_fingerprint": action.output_fingerprint,
    }


def shadow_activation_governance_proof_columns(
    proof: SingleOperatorTwoStepActivationProof,
) -> dict[str, Any]:
    return {
        "governance_mode": proof.governance_mode,
        "authorization_id": proof.authorization_id,
        "authorization_fingerprint": proof.authorization_fingerprint,
        "designated_operator_principal_id": proof.designated_operator_principal_id,
        "initiate_action_id": proof.initiate_action_id,
        "initiate_action_fingerprint": proof.initiate_action_fingerprint,
        "confirm_action_id": proof.confirm_action_id,
        "confirm_action_fingerprint": proof.confirm_action_fingerprint,
        "initiated_at": proof.initiated_at,
        "earliest_confirm_at": proof.earliest_confirm_at,
        "confirmed_at": proof.confirmed_at,
        "expires_at": proof.expires_at,
        "readiness_id": proof.readiness_id,
        "readiness_fingerprint": proof.readiness_fingerprint,
        "observed_activation_head": proof.observed_activation_head,
        "adoption_id": proof.adoption_id,
        "source_gate_id": proof.source_gate_id,
        "source_gate_fingerprint": proof.source_gate_fingerprint,
        "policy_fingerprint": proof.policy_fingerprint,
        "proof_fingerprint": proof.proof_fingerprint,
    }


def authorization_snapshot_prefix_length(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[ShadowActivationAuthorizationAction],
) -> int:
    """Rows through the CONFIRM that P9S consumed. Deterministic, not clock-based."""
    if evidence.confirm_action_id is None:
        return 0
    for index, action in enumerate(lineage):
        if action.action_id == evidence.confirm_action_id:
            return index + 1
    return 0


def derive_authorization_snapshot_facts(
    evidence: ShadowActivationTransitionApplyEvidence,
    lineage: list[ShadowActivationAuthorizationAction],
    *,
    now: datetime,
) -> AuthorizationSnapshotFacts:
    prefix = authorization_snapshot_prefix_length(evidence, lineage)
    post_apply = lineage[prefix:]
    revoking = next(
        (
            action
            for action in post_apply
            if action.operator_action.action in TERMINAL_AUTHORIZATION_ACTIONS
        ),
        None,
    )
    expired_after_apply = bool(
        evidence.expires_at is not None and now > evidence.expires_at
    )
    return AuthorizationSnapshotFacts(
        snapshot_prefix_length=prefix,
        snapshot_action_count=prefix,
        total_action_count=len(lineage),
        post_apply_action_count=len(post_apply),
        revoked_after_apply=revoking is not None,
        revoking_action_id=revoking.action_id if revoking else None,
        revoking_action_type=(
            revoking.operator_action.action.value if revoking else None
        ),
        revoking_action_recorded_at=(
            revoking.operator_action.recorded_at if revoking else None
        ),
        authorization_expired_after_apply=expired_after_apply,
    )


def shadow_activation_transition_storage_payload(
    evidence: ShadowActivationTransitionApplyEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def shadow_activation_transition_from_storage_payload(
    payload: dict[str, Any],
) -> ShadowActivationTransitionApplyEvidence:
    return ShadowActivationTransitionApplyEvidence.model_validate(
        _jsonable(dict(payload))
    )


def shadow_activation_transition_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> RankingRolloutActivationTransitionEvidence:
    return RankingRolloutActivationTransitionEvidence.model_validate(
        _jsonable(dict(payload))
    )


def shadow_activation_authorization_lineage_from_storage_payload(
    payload: dict[str, Any],
) -> ShadowActivationAuthorizationAction:
    return ShadowActivationAuthorizationAction.model_validate(_jsonable(dict(payload)))


def shadow_activation_source_gate_from_storage_payload(
    payload: dict[str, Any] | None,
) -> CandidateRankingRolloutGateEvidence | None:
    if payload is None:
        return None
    return CandidateRankingRolloutGateEvidence.model_validate(_jsonable(dict(payload)))


def shadow_activation_transition_review_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", SHADOW_ACTIVATION_TRANSITION_PERSISTENCE_SCHEMA_VERSION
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
