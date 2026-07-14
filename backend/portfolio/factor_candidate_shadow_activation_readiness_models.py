"""P9Q DRY_RUN_ARMED shadow-activation readiness evidence models.

P9Q is a DB-persisted readiness gate that decides whether a currently
``DRY_RUN_ARMED`` rollout can move to a future, separately authorized
``ACTIVATE_SHADOW`` phase. It produces evidence only. It never calls the P8U
state machine, never appends activation or authorization journals, never starts
dual-write, and never opens order / OMS / KIS / broker / network paths.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_arm_dry_run_transition_persistence_models import (
    ArmDryRunTransitionPersistenceStatus,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationPersistenceStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)


SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION = "p9q.v1"

SHADOW_ACTIVATION_FALSE_FLAG_KEYS = (
    "transition_applied",
    "arm_dry_run_applied",
    "activate_shadow_applied",
    "shadow_activated",
    "shadow_activation_authorized",
    "rollout_started",
    "dual_write_started",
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


class ShadowActivationReadinessStatus(StrEnum):
    SHADOW_ACTIVATION_READY_CANDIDATE = "SHADOW_ACTIVATION_READY_CANDIDATE"
    SHADOW_ACTIVATION_READINESS_BLOCKED = "SHADOW_ACTIVATION_READINESS_BLOCKED"
    SHADOW_ACTIVATION_READINESS_DISPUTED = "SHADOW_ACTIVATION_READINESS_DISPUTED"


class ShadowActivationReadinessReviewDecision(StrEnum):
    ACK = "ACK"
    DISPUTE = "DISPUTE"


class ShadowActivationReadinessLineageType(StrEnum):
    P9O_ARM_DRY_RUN_CLOSE = "P9O_ARM_DRY_RUN_CLOSE"
    P9N_ARM_DRY_RUN_APPLY = "P9N_ARM_DRY_RUN_APPLY"
    P9P_START_AUTHORIZATION_AUDIT = "P9P_START_AUTHORIZATION_AUDIT"
    P9M_START_AUTHORIZATION = "P9M_START_AUTHORIZATION"
    P9L_NEW_ROLLOUT_READINESS = "P9L_NEW_ROLLOUT_READINESS"
    P9J_RESET_CLOSE = "P9J_RESET_CLOSE"
    P9I_RESET_APPLY = "P9I_RESET_APPLY"
    P9K_RESET_AUTHORIZATION = "P9K_RESET_AUTHORIZATION"
    P9E_ROLLBACK_CLOSE = "P9E_ROLLBACK_CLOSE"
    P9C_CONFIRM_AUTHORIZATION = "P9C_CONFIRM_AUTHORIZATION"
    P9B_CONFIRM_CANDIDATE = "P9B_CONFIRM_CANDIDATE"
    P9A_ROLLBACK_APPLY = "P9A_ROLLBACK_APPLY"
    P8Z_REQUEST_AUTHORIZATION = "P8Z_REQUEST_AUTHORIZATION"
    P8Y_MONITORING_CANDIDATE = "P8Y_MONITORING_CANDIDATE"
    P8X_MONITORING_SUMMARY = "P8X_MONITORING_SUMMARY"
    P8U_CONFIRM_TRANSITION = "P8U_CONFIRM_TRANSITION"
    P8U_RESET_TRANSITION = "P8U_RESET_TRANSITION"
    P8U_ARM_DRY_RUN_TRANSITION = "P8U_ARM_DRY_RUN_TRANSITION"
    P8T_PROMOTION_GATE = "P8T_PROMOTION_GATE"
    P8S_ADOPTION = "P8S_ADOPTION"
    P8R_SOURCE_GATE = "P8R_SOURCE_GATE"


SHADOW_ACTIVATION_LINEAGE_SEQUENCE = (
    ShadowActivationReadinessLineageType.P9O_ARM_DRY_RUN_CLOSE,
    ShadowActivationReadinessLineageType.P9N_ARM_DRY_RUN_APPLY,
    ShadowActivationReadinessLineageType.P9P_START_AUTHORIZATION_AUDIT,
    ShadowActivationReadinessLineageType.P9M_START_AUTHORIZATION,
    ShadowActivationReadinessLineageType.P9L_NEW_ROLLOUT_READINESS,
    ShadowActivationReadinessLineageType.P9J_RESET_CLOSE,
    ShadowActivationReadinessLineageType.P9I_RESET_APPLY,
    ShadowActivationReadinessLineageType.P9K_RESET_AUTHORIZATION,
    ShadowActivationReadinessLineageType.P9E_ROLLBACK_CLOSE,
    ShadowActivationReadinessLineageType.P9C_CONFIRM_AUTHORIZATION,
    ShadowActivationReadinessLineageType.P9B_CONFIRM_CANDIDATE,
    ShadowActivationReadinessLineageType.P9A_ROLLBACK_APPLY,
    ShadowActivationReadinessLineageType.P8Z_REQUEST_AUTHORIZATION,
    ShadowActivationReadinessLineageType.P8Y_MONITORING_CANDIDATE,
    ShadowActivationReadinessLineageType.P8X_MONITORING_SUMMARY,
    ShadowActivationReadinessLineageType.P8U_CONFIRM_TRANSITION,
    ShadowActivationReadinessLineageType.P8U_RESET_TRANSITION,
    ShadowActivationReadinessLineageType.P8U_ARM_DRY_RUN_TRANSITION,
    ShadowActivationReadinessLineageType.P8T_PROMOTION_GATE,
    ShadowActivationReadinessLineageType.P8S_ADOPTION,
    ShadowActivationReadinessLineageType.P8R_SOURCE_GATE,
)

REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.DRY_RUN_ARMED
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.DRY_RUN
PROPOSED_ACTION = RankingActivationAction.ACTIVATE_SHADOW
PROPOSED_TO_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
PROPOSED_OUTPUT_MODE = ACTIVATION_OUTPUT_MODES[PROPOSED_TO_STATE]


class ShadowActivationReadinessObservation(BaseModel):
    """Fresh source facts used to derive P9Q status."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    structural_ok: bool
    arm_dry_run_close_status: ArmDryRunTransitionPersistenceStatus | None
    p9p_authorization_status: NewRolloutStartAuthorizationPersistenceStatus | None
    p9l_current_status: NewRolloutReadinessStatus | None
    arm_dry_run_transition_closed: bool
    arm_dry_run_replay_verified: bool
    authorization_audit_verified: bool
    authorization_valid_at_apply: bool
    authorization_currently_expired: bool
    authorization_expired_after_apply: bool
    authorization_revoked_before_apply: bool
    authorization_revoked_after_apply: bool
    historical_readiness_verified: bool
    activation_binding_verified: bool
    source_gate_verified: bool
    lineage_verified: bool
    p9o_p9p_consumption_match: bool
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )


class ShadowActivationReadinessReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^SARR-[0-9a-f]{24}$")
    schema_version: str = SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION
    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: ShadowActivationReadinessReviewDecision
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
    def validate_identifier(self) -> "ShadowActivationReadinessReview":
        expected = "SARR-" + shadow_activation_readiness_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("shadow activation readiness review ID mismatch")
        return self


class ShadowActivationReadinessEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    schema_version: str = SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION
    readiness_status: ShadowActivationReadinessStatus
    evaluated_at: datetime
    arm_dry_run_apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    arm_dry_run_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    arm_dry_run_close_status: ArmDryRunTransitionPersistenceStatus
    new_rollout_start_authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    new_rollout_readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    new_rollout_readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reset_apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    reset_authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    rollback_close_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    reset_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    proposed_action: RankingActivationAction = PROPOSED_ACTION
    proposed_from_state: RankingRolloutActivationState = REQUIRED_ACTIVATION_STATE
    proposed_to_state: RankingRolloutActivationState = PROPOSED_TO_STATE
    proposed_output_mode: RankingRolloutOutputMode = PROPOSED_OUTPUT_MODE
    dual_operator_required: bool = True
    required_transition_operators: int = 2
    arm_dry_run_transition_closed: bool
    arm_dry_run_replay_verified: bool
    authorization_audit_verified: bool
    authorization_valid_at_apply: bool
    authorization_currently_expired: bool
    authorization_expired_after_apply: bool
    authorization_revoked_before_apply: bool
    authorization_revoked_after_apply: bool
    historical_readiness_verified: bool
    activation_binding_verified: bool
    source_gate_verified: bool
    lineage_verified: bool
    shadow_activation_ready_candidate: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    transition_applied: bool = False
    arm_dry_run_applied: bool = False
    activate_shadow_applied: bool = False
    shadow_activated: bool = False
    shadow_activation_authorized: bool = False
    rollout_started: bool = False
    dual_write_started: bool = False
    activation_applied: bool = False
    ranking_application_allowed: bool = False
    ranking_replacement_allowed: bool = False
    candidate_selection_replacement_allowed: bool = False
    adopted_ranking_authoritative: bool = False
    target_weight_replacement_allowed: bool = False
    order_intent_allowed: bool = False
    target_order_path_allowed: bool = False
    oms_submit_allowed: bool = False
    broker_order_allowed: bool = False
    kis_path_allowed: bool = False
    rollback_executed: bool = False
    rollback_execution_allowed: bool = False
    virtual_execution_allowed: bool = False
    order_submission_allowed: bool = False
    signing_allowed: bool = False
    cash_order_allowed: bool = False
    submitted: bool = False
    order_endpoint_called: bool = False
    signing_endpoint_called: bool = False
    cash_order_endpoint_called: bool = False
    oms_submit_attempted: bool = False
    live_auto_enabled: bool = False
    kis_real_order_enabled: bool = False
    paper_order_allowed: bool = False
    oms_draft_allowed: bool = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("missing_inputs")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("evaluated_at", "generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "ShadowActivationReadinessEvidence":
        ready = (
            self.readiness_status
            is ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE
        )
        if ready != self.shadow_activation_ready_candidate:
            raise ValueError("ready candidate flag must match status")
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9Q safety flag must be false: {key}")
        if (
            self.proposed_action is not RankingActivationAction.ACTIVATE_SHADOW
            or self.proposed_from_state is not RankingRolloutActivationState.DRY_RUN_ARMED
            or self.proposed_to_state is not RankingRolloutActivationState.SHADOW_ACTIVE
            or self.proposed_output_mode is not RankingRolloutOutputMode.DUAL_WRITE_SHADOW
            or self.dual_operator_required is not True
            or self.required_transition_operators != 2
        ):
            raise ValueError("canonical ACTIVATE_SHADOW metadata required")
        if ready:
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("ready candidate requires DRY_RUN_ARMED")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("ready candidate requires DRY_RUN output")
            if (
                self.arm_dry_run_transition_id is None
                or self.observed_activation_head != self.arm_dry_run_transition_id
            ):
                raise ValueError("ready candidate requires linked ARM_DRY_RUN head")
            if not (
                self.arm_dry_run_transition_closed
                and self.arm_dry_run_replay_verified
                and self.authorization_audit_verified
                and self.authorization_valid_at_apply
                and self.historical_readiness_verified
                and self.activation_binding_verified
                and self.source_gate_verified
                and self.lineage_verified
            ):
                raise ValueError("ready candidate requires every check verified")
            if (
                self.authorization_revoked_before_apply
                or self.authorization_revoked_after_apply
            ):
                raise ValueError("ready candidate cannot be revoked")
            if (
                self.arm_dry_run_close_status
                is not ArmDryRunTransitionPersistenceStatus.ARM_DRY_RUN_TRANSITION_CLOSED
            ):
                raise ValueError("ready candidate requires closed ARM_DRY_RUN")
        fingerprint = shadow_activation_readiness_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("shadow activation readiness fingerprint mismatch")
        if self.readiness_id != "SARE-" + fingerprint[:24]:
            raise ValueError("shadow activation readiness ID mismatch")
        return self


class ShadowActivationReadinessLineageEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sequence_index: int = Field(ge=0)
    lineage_type: ShadowActivationReadinessLineageType
    lineage_id: str = Field(min_length=1, max_length=64)
    fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    previous_lineage_id: str | None = Field(default=None, max_length=64)


class ShadowActivationReadinessPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    lineage_row_count: int = Field(ge=0)
    stored: bool
    idempotent: bool


class StoredShadowActivationReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ShadowActivationReadinessEvidence
    lineage: list[ShadowActivationReadinessLineageEntry] = Field(default_factory=list)
    reviews: list[ShadowActivationReadinessReview] = Field(default_factory=list)
    evidence_status: ShadowActivationReadinessStatus
    persisted_at: datetime


def shadow_activation_readiness_columns(
    evidence: ShadowActivationReadinessEvidence,
) -> dict[str, Any]:
    return {
        "readiness_id": evidence.readiness_id,
        "schema_version": evidence.schema_version,
        "readiness_status": evidence.readiness_status.value,
        "arm_dry_run_apply_id": evidence.arm_dry_run_apply_id,
        "arm_dry_run_apply_fingerprint": evidence.arm_dry_run_apply_fingerprint,
        "arm_dry_run_close_status": evidence.arm_dry_run_close_status.value,
        "new_rollout_start_authorization_id": (
            evidence.new_rollout_start_authorization_id
        ),
        "authorization_fingerprint": evidence.authorization_fingerprint,
        "new_rollout_readiness_id": evidence.new_rollout_readiness_id,
        "new_rollout_readiness_fingerprint": (
            evidence.new_rollout_readiness_fingerprint
        ),
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "monitoring_candidate_id": evidence.monitoring_candidate_id,
        "summary_id": evidence.summary_id,
        "confirm_transition_id": evidence.confirm_transition_id,
        "reset_transition_id": evidence.reset_transition_id,
        "arm_dry_run_transition_id": evidence.arm_dry_run_transition_id,
        "adoption_id": evidence.adoption_id,
        "source_gate_id": evidence.source_gate_id,
        "source_gate_fingerprint": evidence.source_gate_fingerprint,
        "policy_fingerprint": evidence.policy_fingerprint,
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "observed_activation_head": evidence.observed_activation_head,
        "proposed_action": evidence.proposed_action.value,
        "proposed_from_state": evidence.proposed_from_state.value,
        "proposed_to_state": evidence.proposed_to_state.value,
        "proposed_output_mode": evidence.proposed_output_mode.value,
        "dual_operator_required": evidence.dual_operator_required,
        "required_transition_operators": evidence.required_transition_operators,
        "arm_dry_run_transition_closed": evidence.arm_dry_run_transition_closed,
        "arm_dry_run_replay_verified": evidence.arm_dry_run_replay_verified,
        "authorization_audit_verified": evidence.authorization_audit_verified,
        "authorization_valid_at_apply": evidence.authorization_valid_at_apply,
        "authorization_currently_expired": evidence.authorization_currently_expired,
        "authorization_expired_after_apply": evidence.authorization_expired_after_apply,
        "authorization_revoked_before_apply": (
            evidence.authorization_revoked_before_apply
        ),
        "authorization_revoked_after_apply": evidence.authorization_revoked_after_apply,
        "historical_readiness_verified": evidence.historical_readiness_verified,
        "activation_binding_verified": evidence.activation_binding_verified,
        "source_gate_verified": evidence.source_gate_verified,
        "lineage_verified": evidence.lineage_verified,
        "shadow_activation_ready_candidate": (
            evidence.shadow_activation_ready_candidate
        ),
        "output_fingerprint": evidence.output_fingerprint,
    }


def shadow_activation_readiness_false_flags(
    evidence: ShadowActivationReadinessEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in SHADOW_ACTIVATION_FALSE_FLAG_KEYS}


def shadow_activation_readiness_lineage_columns(
    entry: ShadowActivationReadinessLineageEntry,
) -> dict[str, Any]:
    return {
        "sequence_index": entry.sequence_index,
        "lineage_type": entry.lineage_type.value,
        "lineage_id": entry.lineage_id,
        "fingerprint": entry.fingerprint,
        "previous_lineage_id": entry.previous_lineage_id,
    }


def shadow_activation_readiness_storage_payload(
    evidence: ShadowActivationReadinessEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def shadow_activation_readiness_from_storage_payload(
    payload: dict[str, Any],
) -> ShadowActivationReadinessEvidence:
    return ShadowActivationReadinessEvidence.model_validate(_jsonable(dict(payload)))


def shadow_activation_readiness_fingerprint(
    value: ShadowActivationReadinessEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION)
    for key in ("readiness_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def shadow_activation_readiness_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", SHADOW_ACTIVATION_READINESS_SCHEMA_VERSION)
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
