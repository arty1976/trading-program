"""P9R shadow-activation authorization evidence models.

P9R is the authorization gate that sits after a clean P9Q
``SHADOW_ACTIVATION_READY_CANDIDATE`` and before any future P9S ``ACTIVATE_SHADOW``
apply step.

Governance is ``SINGLE_OPERATOR_TWO_STEP``: the production system has exactly one
real decision-maker/operator, so the same verified operator principal must perform
two separate, time-separated actions -- ``INITIATE`` and ``CONFIRM`` -- with
different action IDs, different fingerprints, different timestamps, a minimum
cooldown between them, and both inside the authorization TTL. This is *not* a
two-person approval and it never simulates a second operator.

``SHADOW_ACTIVATION_AUTHORIZED`` only permits a later P9S apply attempt after its
own fresh validation. P9R never calls the P8U state machine, never appends to the
P8U activation journal, never applies ``ACTIVATE_SHADOW``, never starts shadow
dual-write, and never opens order / OMS / KIS / broker / network paths.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)


SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION = "p9r.v1"

DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS = 600
DEFAULT_AUTHORIZATION_TTL_SECONDS = 86400
REQUIRED_OPERATOR_COUNT = 1
REQUIRED_CONFIRMATION_COUNT = 2

REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.DRY_RUN_ARMED
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.DRY_RUN
REQUIRED_HEAD_ACTION = RankingActivationAction.ARM_DRY_RUN
REQUIRED_PREVIOUS_ACTION = RankingActivationAction.RESET

PROPOSED_ACTION = RankingActivationAction.ACTIVATE_SHADOW
PROPOSED_FROM_STATE = RankingRolloutActivationState.DRY_RUN_ARMED
PROPOSED_TO_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
PROPOSED_OUTPUT_MODE = ACTIVATION_OUTPUT_MODES[PROPOSED_TO_STATE]

# ``shadow_activation_authorized`` is deliberately absent: P9R may set exactly that
# one flag true, and only when the derived status is SHADOW_ACTIVATION_AUTHORIZED.
SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS = (
    "transition_applied",
    "arm_dry_run_applied",
    "activate_shadow_applied",
    "shadow_activated",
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


class ShadowActivationAuthorizationGovernanceMode(StrEnum):
    SINGLE_OPERATOR_TWO_STEP = "SINGLE_OPERATOR_TWO_STEP"


class ShadowActivationAuthorizationActionType(StrEnum):
    INITIATE = "INITIATE"
    CONFIRM = "CONFIRM"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class ShadowActivationAuthorizationLifecycle(StrEnum):
    """Journal-replayed lifecycle; blocking and expiry are status overlays."""

    PENDING = "PENDING"
    INITIATED = "INITIATED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


TERMINAL_LIFECYCLES = (
    ShadowActivationAuthorizationLifecycle.REJECTED,
    ShadowActivationAuthorizationLifecycle.WITHDRAWN,
)


class ShadowActivationAuthorizationStatus(StrEnum):
    SHADOW_ACTIVATION_AUTHORIZED = "SHADOW_ACTIVATION_AUTHORIZED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_AWAITING_CONFIRMATION = "AUTHORIZATION_AWAITING_CONFIRMATION"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    AUTHORIZATION_WITHDRAWN = "AUTHORIZATION_WITHDRAWN"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_BLOCKED = "AUTHORIZATION_BLOCKED"


class ShadowActivationAuthorizationPolicy(BaseModel):
    """Single-operator two-step governance policy.

    ``designated_operator_principal_id`` is the one principal allowed to INITIATE
    and CONFIRM. Both action rows embed this policy, so replay can re-derive the
    cooldown and TTL without a wall clock, and a later action can neither shorten
    the cooldown nor reset the TTL.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    governance_mode: ShadowActivationAuthorizationGovernanceMode = (
        ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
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
    def validate_policy(self) -> "ShadowActivationAuthorizationPolicy":
        if (
            self.governance_mode
            is not ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
        ):
            raise ValueError("P9R governance mode must be SINGLE_OPERATOR_TWO_STEP")
        if self.authorization_ttl_seconds <= self.minimum_confirmation_delay_seconds:
            raise ValueError("authorization TTL must exceed the confirmation cooldown")
        return self


class ShadowActivationAuthorizationBinding(BaseModel):
    """Exact P9Q / live-P8U / P8T snapshot captured by every P9R action.

    INITIATE captures it; CONFIRM must re-observe an identical binding. Any drift
    invalidates the pending confirmation and requires a new authorization journal.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    arm_dry_run_apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    arm_dry_run_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    new_rollout_start_authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    new_rollout_readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    reset_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    arm_dry_run_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_activation_head: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")

    @model_validator(mode="after")
    def validate_binding(self) -> "ShadowActivationAuthorizationBinding":
        if self.observed_activation_head != self.arm_dry_run_transition_id:
            raise ValueError("live P8U head must be the linked ARM_DRY_RUN CRAT")
        if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
            raise ValueError("P9R binding requires DRY_RUN_ARMED")
        if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
            raise ValueError("P9R binding requires DRY_RUN output mode")
        return self


class ShadowActivationAuthorizationOperatorAction(BaseModel):
    """One operator step recorded on a P9R journal row.

    Authorization binds to ``operator_principal_id``; the display name is recorded
    for audit only and is never the identity check.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: ShadowActivationAuthorizationActionType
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
    def validate_fingerprint(self) -> "ShadowActivationAuthorizationOperatorAction":
        if (
            shadow_activation_authorization_operator_fingerprint(self)
            != self.action_fingerprint
        ):
            raise ValueError("shadow activation operator fingerprint mismatch")
        return self


class ShadowActivationAuthorizationAction(BaseModel):
    """One hash-chained row of the P9R authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^SHAA-[0-9a-f]{24}$")
    schema_version: str = SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^SHAA-[0-9a-f]{24}$")
    governance_policy: ShadowActivationAuthorizationPolicy
    binding: ShadowActivationAuthorizationBinding
    readiness_status: str = Field(min_length=1, max_length=64)
    operator_action: ShadowActivationAuthorizationOperatorAction
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    shadow_activation_authorized: bool = False
    transition_applied: bool = False
    arm_dry_run_applied: bool = False
    activate_shadow_applied: bool = False
    shadow_activated: bool = False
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

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_action(self) -> "ShadowActivationAuthorizationAction":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        if self.sequence_index == 0 and (
            self.operator_action.action
            is not ShadowActivationAuthorizationActionType.INITIATE
        ):
            raise ValueError("a P9R journal must open with INITIATE")
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        # A journal row never authorizes anything by itself; only the derived
        # evidence may report shadow_activation_authorized=true.
        if self.shadow_activation_authorized is not False:
            raise ValueError("P9R action rows never carry an authorization grant")
        for key in SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9R safety flag must be false: {key}")
        if (
            self.operator_action.operator_principal_id
            != self.governance_policy.designated_operator_principal_id
        ):
            raise ValueError("P9R action must come from the designated operator")
        fingerprint = shadow_activation_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("shadow activation authorization action fingerprint mismatch")
        if self.action_id != "SHAA-" + fingerprint[:24]:
            raise ValueError("shadow activation authorization action ID mismatch")
        return self


class ShadowActivationAuthorizationEvidence(BaseModel):
    """Derived authorization outcome for one P9Q readiness candidate.

    ``SHADOW_ACTIVATION_AUTHORIZED`` means only that a future P9S may attempt
    ``ACTIVATE_SHADOW`` after another complete fresh validation. It does not mean
    P8U was modified, shadow is active, dual-write started, adopted ranking became
    authoritative, candidate selection changed, or an order path opened.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^SHAE-[0-9a-f]{24}$")
    schema_version: str = SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION
    status: ShadowActivationAuthorizationStatus
    lifecycle: ShadowActivationAuthorizationLifecycle
    evaluated_at: datetime
    governance_mode: ShadowActivationAuthorizationGovernanceMode = (
        ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_status: str = Field(min_length=1, max_length=64)
    arm_dry_run_apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    arm_dry_run_apply_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    new_rollout_start_authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    new_rollout_readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    reset_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    observed_activation_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    proposed_action: RankingActivationAction = PROPOSED_ACTION
    proposed_from_state: RankingRolloutActivationState = PROPOSED_FROM_STATE
    proposed_to_state: RankingRolloutActivationState = PROPOSED_TO_STATE
    proposed_output_mode: RankingRolloutOutputMode = PROPOSED_OUTPUT_MODE
    required_operator_count: int = Field(ge=1, le=1)
    required_confirmation_count: int = Field(ge=2, le=2)
    completed_confirmation_count: int = Field(ge=0, le=2)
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
    activation_binding_verified: bool
    source_gate_verified: bool
    lineage_verified: bool
    shadow_activation_authorized: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    transition_applied: bool = False
    arm_dry_run_applied: bool = False
    activate_shadow_applied: bool = False
    shadow_activated: bool = False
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

    @field_validator("initiated_at", "earliest_confirm_at", "confirmed_at", "expires_at")
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "ShadowActivationAuthorizationEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in SHADOW_ACTIVATION_AUTHORIZATION_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9R safety flag must be false: {key}")
        if (
            self.governance_mode
            is not ShadowActivationAuthorizationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
        ):
            raise ValueError("P9R governance mode must be SINGLE_OPERATOR_TWO_STEP")
        if (
            self.proposed_action is not PROPOSED_ACTION
            or self.proposed_from_state is not PROPOSED_FROM_STATE
            or self.proposed_to_state is not PROPOSED_TO_STATE
            or self.proposed_output_mode is not PROPOSED_OUTPUT_MODE
        ):
            raise ValueError("canonical ACTIVATE_SHADOW metadata required")

        if (self.initiated_at is None) != (self.initiated_by_principal_id is None):
            raise ValueError("initiated_at required iff an INITIATE exists")
        if (self.earliest_confirm_at is None) != (self.initiated_at is None):
            raise ValueError("earliest_confirm_at required iff initiated_at is set")
        if (self.expires_at is None) != (self.initiated_at is None):
            raise ValueError("expires_at required iff initiated_at is set")
        if (self.confirmed_at is None) != (self.confirmed_by_principal_id is None):
            raise ValueError("confirmed_at required iff a CONFIRM exists")
        if self.confirmed_at is not None and self.initiated_at is None:
            raise ValueError("CONFIRM requires a preceding INITIATE")
        if self.initiated_at is not None and self.earliest_confirm_at is not None:
            if self.earliest_confirm_at <= self.initiated_at:
                raise ValueError("earliest_confirm_at must follow initiated_at")
        if self.confirmed_at is not None and self.initiated_at is not None:
            if self.confirmed_at <= self.initiated_at:
                raise ValueError("INITIATE and CONFIRM must not share a timestamp")

        expected_confirmations = (1 if self.initiated_at is not None else 0) + (
            1 if self.confirmed_at is not None else 0
        )
        if self.completed_confirmation_count != expected_confirmations:
            raise ValueError("completed_confirmation_count must match recorded steps")

        authorized = (
            self.status is ShadowActivationAuthorizationStatus.SHADOW_ACTIVATION_AUTHORIZED
        )
        if authorized != self.shadow_activation_authorized:
            raise ValueError("shadow_activation_authorized must match the status")
        if authorized:
            if self.lifecycle is not ShadowActivationAuthorizationLifecycle.AUTHORIZED:
                raise ValueError("authorized status requires AUTHORIZED lifecycle")
            if self.completed_confirmation_count != self.required_confirmation_count:
                raise ValueError("authorized status requires two confirmation actions")
            if (
                self.initiated_by_principal_id is None
                or self.confirmed_by_principal_id is None
                or self.initiated_by_principal_id != self.confirmed_by_principal_id
                or self.initiated_by_principal_id
                != self.designated_operator_principal_id
            ):
                raise ValueError(
                    "authorized status requires both actions from the designated operator"
                )
            if (
                self.initiated_at is None
                or self.confirmed_at is None
                or self.earliest_confirm_at is None
                or self.expires_at is None
            ):
                raise ValueError("authorized status requires the full two-step timeline")
            if self.initiated_at >= self.confirmed_at:
                raise ValueError("authorized status requires initiated_at < confirmed_at")
            if self.confirmed_at < self.earliest_confirm_at:
                raise ValueError("authorized status requires the cooldown to elapse")
            if self.confirmed_at > self.expires_at:
                raise ValueError("authorized status requires confirmation within the TTL")
            if not (
                self.cooldown_satisfied
                and self.authorization_within_ttl
                and self.same_principal_verified
                and self.readiness_verified
                and self.activation_binding_verified
                and self.source_gate_verified
                and self.lineage_verified
            ):
                raise ValueError("authorized status requires every check verified")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires DRY_RUN_ARMED")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("authorized status requires DRY_RUN output mode")
            if (
                self.arm_dry_run_transition_id is None
                or self.observed_activation_head != self.arm_dry_run_transition_id
            ):
                raise ValueError("authorized status requires the linked ARM_DRY_RUN head")
            if self.rejected_by_principal_id or self.withdrawn_by_principal_id:
                raise ValueError("authorized status cannot carry REJECT/WITHDRAW")

        fingerprint = shadow_activation_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("shadow activation authorization fingerprint mismatch")
        if self.authorization_id != "SHAE-" + fingerprint[:24]:
            raise ValueError("shadow activation authorization ID mismatch")
        return self


def earliest_confirm_at(initiated_at: datetime, delay_seconds: int) -> datetime:
    """Cooldown boundary is inclusive: CONFIRM at exactly this instant is valid."""
    return initiated_at + timedelta(seconds=delay_seconds)


def authorization_expires_at(initiated_at: datetime, ttl_seconds: int) -> datetime:
    """TTL boundary is inclusive: CONFIRM at exactly this instant is still valid."""
    return initiated_at + timedelta(seconds=ttl_seconds)


def shadow_activation_authorization_operator_fingerprint(
    value: ShadowActivationAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def shadow_activation_authorization_action_fingerprint(
    value: ShadowActivationAuthorizationAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION
    )
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def shadow_activation_authorization_fingerprint(
    value: ShadowActivationAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", SHADOW_ACTIVATION_AUTHORIZATION_SCHEMA_VERSION
    )
    for key in ("authorization_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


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
