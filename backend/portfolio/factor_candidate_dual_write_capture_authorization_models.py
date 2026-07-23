"""P9V dual-write capture authorization evidence models.

P9V consumes a currently clean P9U ``DUAL_WRITE_CAPTURE_READY_CANDIDATE`` and
records permission for a future P9W capture apply attempt. Governance is
``SINGLE_OPERATOR_TWO_STEP``: one real operator performs two separate,
time-separated INITIATE and CONFIRM actions. P9V never runs P8V/P8W, never
creates capture artifacts, never replaces ranking, and never opens order paths.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)


DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION = "p9v.v1"

DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS = 600
DEFAULT_AUTHORIZATION_TTL_SECONDS = 86400
REQUIRED_OPERATOR_COUNT = 1
REQUIRED_CONFIRMATION_COUNT = 2

REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.DUAL_WRITE_SHADOW

DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS = (
    "transition_applied",
    "activate_shadow_applied",
    "capture_started",
    "capture_session_started",
    "capture_execution_started",
    "dual_write_capture_started",
    "capture_manifest_appended",
    "capture_dataset_written",
    "capture_file_written",
    "shadow_output_consumed",
    "comparison_started",
    "comparison_completed",
    "p8v_called",
    "p8w_called",
    "rollout_started",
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


class DualWriteCaptureAuthorizationGovernanceMode(StrEnum):
    SINGLE_OPERATOR_TWO_STEP = "SINGLE_OPERATOR_TWO_STEP"


class DualWriteCaptureAuthorizationActionType(StrEnum):
    INITIATE = "INITIATE"
    CONFIRM = "CONFIRM"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class DualWriteCaptureAuthorizationLifecycle(StrEnum):
    PENDING = "PENDING"
    INITIATED = "INITIATED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


TERMINAL_LIFECYCLES = (
    DualWriteCaptureAuthorizationLifecycle.REJECTED,
    DualWriteCaptureAuthorizationLifecycle.WITHDRAWN,
)


class DualWriteCaptureAuthorizationStatus(StrEnum):
    CAPTURE_AUTHORIZATION_PENDING = "CAPTURE_AUTHORIZATION_PENDING"
    CAPTURE_AUTHORIZATION_AWAITING_CONFIRMATION = (
        "CAPTURE_AUTHORIZATION_AWAITING_CONFIRMATION"
    )
    DUAL_WRITE_CAPTURE_AUTHORIZED = "DUAL_WRITE_CAPTURE_AUTHORIZED"
    CAPTURE_AUTHORIZATION_REJECTED = "CAPTURE_AUTHORIZATION_REJECTED"
    CAPTURE_AUTHORIZATION_WITHDRAWN = "CAPTURE_AUTHORIZATION_WITHDRAWN"
    CAPTURE_AUTHORIZATION_EXPIRED = "CAPTURE_AUTHORIZATION_EXPIRED"
    CAPTURE_AUTHORIZATION_BLOCKED = "CAPTURE_AUTHORIZATION_BLOCKED"


class DualWriteCaptureAuthorizationPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    governance_mode: DualWriteCaptureAuthorizationGovernanceMode = (
        DualWriteCaptureAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    minimum_confirmation_delay_seconds: int = Field(
        default=DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS, ge=1
    )
    authorization_ttl_seconds: int = Field(
        default=DEFAULT_AUTHORIZATION_TTL_SECONDS, ge=1
    )
    required_operator_count: int = Field(default=REQUIRED_OPERATOR_COUNT, ge=1, le=1)
    required_confirmation_count: int = Field(
        default=REQUIRED_CONFIRMATION_COUNT, ge=2, le=2
    )

    @field_validator("designated_operator_principal_id")
    @classmethod
    def normalize_principal(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("designated_operator_principal_id must not be blank")
        return value

    @model_validator(mode="after")
    def validate_policy(self) -> "DualWriteCaptureAuthorizationPolicy":
        if (
            self.governance_mode
            is not DualWriteCaptureAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
        ):
            raise ValueError("P9V governance mode must be SINGLE_OPERATOR_TWO_STEP")
        if self.authorization_ttl_seconds <= self.minimum_confirmation_delay_seconds:
            raise ValueError("authorization TTL must exceed the confirmation cooldown")
        return self


class DualWriteCaptureAuthorizationBinding(BaseModel):
    """Exact P9U readiness, live P8U head, and capture-prerequisite snapshot."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_status: str = Field(min_length=1, max_length=80)
    shadow_activation_apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    shadow_activation_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    shadow_activation_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    shadow_activation_authorization_id: str | None = Field(
        default=None, pattern=r"^SHAE-[0-9a-f]{24}$"
    )
    shadow_activation_readiness_id: str | None = Field(
        default=None, pattern=r"^SARE-[0-9a-f]{24}$"
    )
    arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    governance_mode: str = Field(min_length=1, max_length=40)
    governance_proof_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_activation_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    capture_schema_version: str = Field(min_length=1, max_length=20)
    shadow_output_schema_version: str = Field(min_length=1, max_length=20)
    comparison_schema_version: str = Field(min_length=1, max_length=20)
    capture_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    capture_bound_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    capture_session_key: str | None = Field(default=None, min_length=1, max_length=120)
    minimum_observation_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_binding(self) -> "DualWriteCaptureAuthorizationBinding":
        if self.observed_activation_head != self.shadow_activation_transition_id:
            raise ValueError("P9V binding requires the P9S CRAT as live head")
        if self.capture_bound_transition_id != self.shadow_activation_transition_id:
            raise ValueError("P9V capture prerequisite must bind the live P9S CRAT")
        if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
            raise ValueError("P9V binding requires SHADOW_ACTIVE")
        if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
            raise ValueError("P9V binding requires DUAL_WRITE_SHADOW")
        if self.governance_mode != "SINGLE_OPERATOR_TWO_STEP":
            raise ValueError("P9V binding requires single-operator governance")
        return self


class DualWriteCaptureAuthorizationOperatorAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: DualWriteCaptureAuthorizationActionType
    operator_principal_id: str = Field(min_length=1, max_length=120)
    operator_display_name: str | None = Field(default=None, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    recorded_at: datetime
    action_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_principal_id", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator principal and reason must not be blank")
        return value

    @field_validator("operator_display_name")
    @classmethod
    def normalize_display_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("recorded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("recorded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "DualWriteCaptureAuthorizationOperatorAction":
        if (
            dual_write_capture_authorization_operator_fingerprint(self)
            != self.action_fingerprint
        ):
            raise ValueError("dual-write capture operator fingerprint mismatch")
        return self


class DualWriteCaptureAuthorizationAction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^DCAA-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^DCAA-[0-9a-f]{24}$")
    governance_policy: DualWriteCaptureAuthorizationPolicy
    binding: DualWriteCaptureAuthorizationBinding
    operator_action: DualWriteCaptureAuthorizationOperatorAction
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    dual_write_capture_authorized: bool = False
    transition_applied: bool = False
    activate_shadow_applied: bool = False
    capture_started: bool = False
    capture_session_started: bool = False
    capture_execution_started: bool = False
    dual_write_capture_started: bool = False
    capture_manifest_appended: bool = False
    capture_dataset_written: bool = False
    capture_file_written: bool = False
    shadow_output_consumed: bool = False
    comparison_started: bool = False
    comparison_completed: bool = False
    p8v_called: bool = False
    p8w_called: bool = False
    rollout_started: bool = False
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

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_action(self) -> "DualWriteCaptureAuthorizationAction":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        if self.sequence_index == 0 and (
            self.operator_action.action is not DualWriteCaptureAuthorizationActionType.INITIATE
        ):
            raise ValueError("a P9V journal must open with INITIATE")
        if self.dual_write_capture_authorized is not False:
            raise ValueError("P9V action rows never carry an authorization grant")
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9V safety flag must be false: {key}")
        if (
            self.operator_action.operator_principal_id
            != self.governance_policy.designated_operator_principal_id
        ):
            raise ValueError("P9V action must come from the designated operator")
        fingerprint = dual_write_capture_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture action fingerprint mismatch")
        if self.action_id != "DCAA-" + fingerprint[:24]:
            raise ValueError("dual-write capture action ID mismatch")
        return self


class DualWriteCaptureAuthorizationEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^DCAE-[0-9a-f]{24}$")
    schema_version: str = DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION
    status: DualWriteCaptureAuthorizationStatus
    lifecycle: DualWriteCaptureAuthorizationLifecycle
    evaluated_at: datetime
    governance_mode: DualWriteCaptureAuthorizationGovernanceMode = (
        DualWriteCaptureAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    required_operator_count: int = Field(ge=1, le=1)
    required_confirmation_count: int = Field(ge=2, le=2)
    completed_confirmation_count: int = Field(ge=0, le=2)
    readiness_id: str = Field(pattern=r"^DCRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_status: str = Field(min_length=1, max_length=80)
    shadow_activation_apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    shadow_activation_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    shadow_activation_close_status: str | None = Field(default=None, max_length=80)
    shadow_activation_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    shadow_activation_authorization_id: str | None = Field(
        default=None, pattern=r"^SHAE-[0-9a-f]{24}$"
    )
    shadow_activation_readiness_id: str | None = Field(
        default=None, pattern=r"^SARE-[0-9a-f]{24}$"
    )
    arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    governance_proof_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_activation_state: RankingRolloutActivationState | None = None
    observed_output_mode: RankingRolloutOutputMode | None = None
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    capture_schema_version: str = Field(min_length=1, max_length=20)
    shadow_output_schema_version: str = Field(min_length=1, max_length=20)
    comparison_schema_version: str = Field(min_length=1, max_length=20)
    capture_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    capture_bound_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    capture_session_key: str | None = Field(default=None, min_length=1, max_length=120)
    minimum_observation_count: int = Field(ge=0)
    initiated_by_principal_id: str | None = Field(default=None, max_length=120)
    confirmed_by_principal_id: str | None = Field(default=None, max_length=120)
    initiated_at: datetime | None = None
    earliest_confirm_at: datetime | None = None
    confirmed_at: datetime | None = None
    expires_at: datetime | None = None
    rejected_by_principal_id: str | None = Field(default=None, max_length=120)
    withdrawn_by_principal_id: str | None = Field(default=None, max_length=120)
    cooldown_satisfied: bool
    authorization_within_ttl: bool
    same_principal_verified: bool
    readiness_verified: bool
    live_activation_verified: bool
    capture_prerequisite_verified: bool
    source_gate_verified: bool
    lineage_verified: bool
    dual_write_capture_authorized: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    transition_applied: bool = False
    activate_shadow_applied: bool = False
    capture_started: bool = False
    capture_session_started: bool = False
    capture_execution_started: bool = False
    dual_write_capture_started: bool = False
    capture_manifest_appended: bool = False
    capture_dataset_written: bool = False
    capture_file_written: bool = False
    shadow_output_consumed: bool = False
    comparison_started: bool = False
    comparison_completed: bool = False
    p8v_called: bool = False
    p8w_called: bool = False
    rollout_started: bool = False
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

    @field_validator("initiated_at", "earliest_confirm_at", "confirmed_at", "expires_at")
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "DualWriteCaptureAuthorizationEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9V safety flag must be false: {key}")
        authorized = (
            self.status
            is DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED
        )
        if authorized != self.dual_write_capture_authorized:
            raise ValueError("dual_write_capture_authorized must match status")
        if (self.initiated_at is None) != (self.initiated_by_principal_id is None):
            raise ValueError("initiated_at required iff INITIATE exists")
        if (self.earliest_confirm_at is None) != (self.initiated_at is None):
            raise ValueError("earliest_confirm_at required iff initiated_at is set")
        if (self.expires_at is None) != (self.initiated_at is None):
            raise ValueError("expires_at required iff initiated_at is set")
        if (self.confirmed_at is None) != (self.confirmed_by_principal_id is None):
            raise ValueError("confirmed_at required iff CONFIRM exists")
        expected_steps = (1 if self.initiated_at else 0) + (
            1 if self.confirmed_at else 0
        )
        if self.completed_confirmation_count != expected_steps:
            raise ValueError("completed_confirmation_count must match recorded steps")
        if authorized:
            if self.lifecycle is not DualWriteCaptureAuthorizationLifecycle.AUTHORIZED:
                raise ValueError("authorized status requires AUTHORIZED lifecycle")
            if self.completed_confirmation_count != self.required_confirmation_count:
                raise ValueError("authorized status requires two actions")
            if (
                self.initiated_by_principal_id is None
                or self.confirmed_by_principal_id is None
                or self.initiated_by_principal_id != self.confirmed_by_principal_id
                or self.initiated_by_principal_id
                != self.designated_operator_principal_id
            ):
                raise ValueError("authorized status requires the same designated principal")
            if (
                self.confirmed_at is None
                or self.initiated_at is None
                or self.earliest_confirm_at is None
                or self.expires_at is None
                or self.confirmed_at <= self.initiated_at
                or self.confirmed_at < self.earliest_confirm_at
                or self.confirmed_at > self.expires_at
            ):
                raise ValueError("authorized status requires valid cooldown/TTL timeline")
            if not (
                self.cooldown_satisfied
                and self.authorization_within_ttl
                and self.same_principal_verified
                and self.readiness_verified
                and self.live_activation_verified
                and self.capture_prerequisite_verified
                and self.source_gate_verified
                and self.lineage_verified
            ):
                raise ValueError("authorized status requires every source check")
            if self.rejected_by_principal_id or self.withdrawn_by_principal_id:
                raise ValueError("authorized status cannot carry terminal action")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires SHADOW_ACTIVE")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("authorized status requires DUAL_WRITE_SHADOW")
            for key in (
                "shadow_activation_transition_id",
                "shadow_activation_authorization_id",
                "shadow_activation_readiness_id",
                "governance_proof_fingerprint",
                "adoption_id",
                "observed_activation_head",
                "capture_policy_fingerprint",
                "capture_bound_transition_id",
                "capture_session_key",
            ):
                if getattr(self, key) is None:
                    raise ValueError(f"authorized status requires {key}")
            if self.observed_activation_head != self.shadow_activation_transition_id:
                raise ValueError("authorized status requires exact P9S CRAT head")
            if self.capture_bound_transition_id != self.shadow_activation_transition_id:
                raise ValueError("authorized status requires capture bound to P9S CRAT")
        fingerprint = dual_write_capture_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("dual-write capture authorization fingerprint mismatch")
        if self.authorization_id != "DCAE-" + fingerprint[:24]:
            raise ValueError("dual-write capture authorization ID mismatch")
        return self


def earliest_confirm_at(initiated_at: datetime, delay_seconds: int) -> datetime:
    return initiated_at + timedelta(seconds=delay_seconds)


def authorization_expires_at(initiated_at: datetime, ttl_seconds: int) -> datetime:
    return initiated_at + timedelta(seconds=ttl_seconds)


def dual_write_capture_authorization_operator_fingerprint(
    value: DualWriteCaptureAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_authorization_action_fingerprint(
    value: DualWriteCaptureAuthorizationAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION)
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def dual_write_capture_authorization_fingerprint(
    value: DualWriteCaptureAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", DUAL_WRITE_CAPTURE_AUTHORIZATION_SCHEMA_VERSION)
    payload["network_calls"] = 0
    for key in DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS:
        payload[key] = False
    for key in ("authorization_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def false_flag_payload() -> dict[str, object]:
    return {
        "network_calls": 0,
        "dual_write_capture_authorized": False,
        **{key: False for key in DUAL_WRITE_CAPTURE_AUTHORIZATION_FALSE_FLAG_KEYS},
    }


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
