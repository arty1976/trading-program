"""P9M new-rollout start authorization gate evidence models.

P9M is the two-operator authorization gate that sits after a clean P9L
``NEW_ROLLOUT_READY_CANDIDATE`` and before any future P8U ``ARM_DRY_RUN`` apply
step. It authorizes that a later phase may arm dry-run; it never starts a
rollout, never appends to the P8U activation journal, never replaces ranking or
candidate selection, and never touches order / OMS / KIS / broker / network
paths.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)


NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION = "p9m.v1"

REQUIRED_APPROVAL_COUNT = 2
DEFAULT_APPROVAL_TTL_HOURS = 24

AUTHORIZED_ACTION = RankingActivationAction.ARM_DRY_RUN.value
AUTHORIZED_FROM_STATE = RankingRolloutActivationState.DISABLED.value
AUTHORIZED_TO_STATE = RankingRolloutActivationState.DRY_RUN_ARMED.value

REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.DISABLED
REQUIRED_OUTPUT_MODE = RankingRolloutOutputMode.NONE

NEW_ROLLOUT_START_FALSE_FLAG_KEYS = (
    "rollout_started",
    "transition_applied",
    "arm_dry_run_applied",
    "dry_run_armed",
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
)


class NewRolloutStartAuthorizationAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class NewRolloutStartAuthorizationLifecycle(StrEnum):
    """Journal-replayed lifecycle; blocking and expiry are status overlays."""

    PENDING = "PENDING"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


TERMINAL_LIFECYCLES = (
    NewRolloutStartAuthorizationLifecycle.REJECTED,
    NewRolloutStartAuthorizationLifecycle.WITHDRAWN,
)


class NewRolloutStartAuthorizationStatus(StrEnum):
    NEW_ROLLOUT_START_AUTHORIZED = "NEW_ROLLOUT_START_AUTHORIZED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_PARTIALLY_APPROVED = "AUTHORIZATION_PARTIALLY_APPROVED"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    AUTHORIZATION_WITHDRAWN = "AUTHORIZATION_WITHDRAWN"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_BLOCKED = "AUTHORIZATION_BLOCKED"


class NewRolloutStartAuthorizationOperatorAction(BaseModel):
    """Explicit operator sign-off recorded on every P9M journal row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: NewRolloutStartAuthorizationAction
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    recorded_at: datetime
    action_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator text fields must not be blank")
        return value

    @field_validator("recorded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("recorded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "NewRolloutStartAuthorizationOperatorAction":
        if (
            new_rollout_start_authorization_operator_fingerprint(self)
            != self.action_fingerprint
        ):
            raise ValueError("new rollout start operator fingerprint mismatch")
        return self


class NewRolloutStartAuthorizationActionEvidence(BaseModel):
    """One hash-chained row of the P9M authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^NSAA-[0-9a-f]{24}$")
    schema_version: str = NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^NSAA-[0-9a-f]{24}$")
    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    operator_action: NewRolloutStartAuthorizationOperatorAction
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    rollout_started: Literal[False] = False
    transition_applied: Literal[False] = False
    arm_dry_run_applied: Literal[False] = False
    dry_run_armed: Literal[False] = False
    shadow_activated: Literal[False] = False
    activation_applied: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    target_order_path_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    broker_order_allowed: Literal[False] = False
    kis_path_allowed: Literal[False] = False
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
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
    def validate_evidence(self) -> "NewRolloutStartAuthorizationActionEvidence":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        fingerprint = new_rollout_start_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("new rollout start action fingerprint mismatch")
        if self.action_id != "NSAA-" + fingerprint[:24]:
            raise ValueError("new rollout start action ID mismatch")
        return self


class NewRolloutStartAuthorizationEvidence(BaseModel):
    """Authorization outcome for one P9L readiness candidate.

    ``NEW_ROLLOUT_START_AUTHORIZED`` permits a later P9N/P8U apply path to run
    ``ARM_DRY_RUN`` after doing its own checks. P9M itself applies no transition.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    schema_version: str = NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION
    status: NewRolloutStartAuthorizationStatus
    lifecycle: NewRolloutStartAuthorizationLifecycle
    evaluated_at: datetime
    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reset_close_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    reset_apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    reset_authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    rollback_close_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    reset_transition_id: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    proposed_action: Literal["ARM_DRY_RUN"] = "ARM_DRY_RUN"
    proposed_from_state: Literal["DISABLED"] = "DISABLED"
    proposed_to_state: Literal["DRY_RUN_ARMED"] = "DRY_RUN_ARMED"
    approval_count: int = Field(ge=0)
    required_approvals: int = Field(ge=1)
    approver_ids: list[str]
    first_approved_at: datetime | None = None
    expires_at: datetime | None = None
    rejected_by: str | None = Field(default=None, max_length=120)
    withdrawn_by: str | None = Field(default=None, max_length=120)
    readiness_verified: bool
    activation_binding_verified: bool
    lineage_verified: bool
    start_authorized: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    rollout_started: Literal[False] = False
    transition_applied: Literal[False] = False
    arm_dry_run_applied: Literal[False] = False
    dry_run_armed: Literal[False] = False
    shadow_activated: Literal[False] = False
    activation_applied: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    target_order_path_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    broker_order_allowed: Literal[False] = False
    kis_path_allowed: Literal[False] = False
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("missing_inputs", "approver_ids")
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("evaluated_at", "generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @field_validator("first_approved_at", "expires_at")
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "NewRolloutStartAuthorizationEvidence":
        if self.proposed_action != AUTHORIZED_ACTION:
            raise ValueError("proposed_action must be ARM_DRY_RUN")
        if (
            self.proposed_from_state != AUTHORIZED_FROM_STATE
            or self.proposed_to_state != AUTHORIZED_TO_STATE
        ):
            raise ValueError("authorization must bind DISABLED -> DRY_RUN_ARMED")
        if self.reset_close_id != self.reset_apply_id:
            raise ValueError("reset_close_id and reset_apply_id must match for P9J RSTE")
        if len(self.approver_ids) != self.approval_count:
            raise ValueError("approver_ids must match approval_count")
        if (self.first_approved_at is None) != (self.approval_count == 0):
            raise ValueError("first_approved_at required iff an approval exists")
        if (self.expires_at is None) != (self.first_approved_at is None):
            raise ValueError("expires_at required iff first_approved_at is set")

        authorized = (
            self.status
            is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
        )
        if authorized != self.start_authorized:
            raise ValueError("start_authorized must match the authorized status")
        if authorized:
            if self.reset_transition_id is None:
                raise ValueError("authorized status requires a P9I RESET CRAT")
            if not (
                self.readiness_verified
                and self.activation_binding_verified
                and self.lineage_verified
            ):
                raise ValueError("authorized status requires all source checks verified")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires DISABLED activation")
            if self.observed_output_mode is not REQUIRED_OUTPUT_MODE:
                raise ValueError("authorized status requires NONE output mode")
            if self.approval_count < self.required_approvals:
                raise ValueError("authorized status requires the approval quorum")
            if (
                self.lifecycle
                is not NewRolloutStartAuthorizationLifecycle.AUTHORIZED
            ):
                raise ValueError("authorized status requires AUTHORIZED lifecycle")

        fingerprint = new_rollout_start_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("new rollout start authorization fingerprint mismatch")
        if self.authorization_id != "NSAE-" + fingerprint[:24]:
            raise ValueError("new rollout start authorization ID mismatch")
        return self


def approval_expires_at(first_approved_at: datetime, ttl_hours: int) -> datetime:
    return first_approved_at + timedelta(hours=ttl_hours)


def new_rollout_start_authorization_operator_fingerprint(
    value: NewRolloutStartAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def new_rollout_start_authorization_action_fingerprint(
    value: NewRolloutStartAuthorizationActionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION)
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def new_rollout_start_authorization_fingerprint(
    value: NewRolloutStartAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", NEW_ROLLOUT_START_AUTHORIZATION_SCHEMA_VERSION)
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
