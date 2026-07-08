"""P9C CONFIRM_ROLLBACK authorization gate evidence models.

P9C is the mirror of P8Z, one transition further along the P8U machine. It
consumes a P9B ``ConfirmRollbackReviewCandidate`` (``CRCC-``) and runs a
two-operator authorization lifecycle over an append-only, hash-chained journal::

    PENDING -> PARTIALLY_APPROVED -> AUTHORIZED
            \\-> REJECTED   \\-> WITHDRAWN   (+ time-derived EXPIRED)

Reaching ``CONFIRM_ROLLBACK_AUTHORIZED`` means an operator *may now manually run*
the P8U ``CONFIRM_ROLLBACK`` action (``ROLLBACK_REQUESTED -> ROLLED_BACK``). P9C
itself never applies that transition: ``transition_applied`` and
``rollback_executed`` are pinned false, as are ``rollback_execution_allowed`` and
every ranking-replacement permission.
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


CANDIDATE_CONFIRM_AUTHORIZATION_SCHEMA_VERSION = "p9c.v1"

# Two distinct operators must approve before a rollback confirmation is authorized.
REQUIRED_APPROVAL_COUNT = 2
DEFAULT_APPROVAL_TTL_HOURS = 24

# The P8U action a successful authorization permits an operator to run manually.
AUTHORIZED_ACTION = RankingActivationAction.CONFIRM_ROLLBACK.value
AUTHORIZED_FROM_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value
AUTHORIZED_TO_STATE = RankingRolloutActivationState.ROLLED_BACK.value

# The P8U journal must currently sit in exactly this state for CONFIRM_ROLLBACK
# to be a legal next transition.
REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED
REQUIRED_ACTIVATION_OUTPUT_MODE = RankingRolloutOutputMode.LEGACY_ONLY


class ConfirmAuthorizationAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class ConfirmAuthorizationLifecycle(StrEnum):
    """Journal-replayed lifecycle; expiry is derived separately from ``now``."""

    PENDING = "PENDING"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


TERMINAL_LIFECYCLES = (
    ConfirmAuthorizationLifecycle.REJECTED,
    ConfirmAuthorizationLifecycle.WITHDRAWN,
)


class ConfirmAuthorizationStatus(StrEnum):
    CONFIRM_ROLLBACK_AUTHORIZED = "CONFIRM_ROLLBACK_AUTHORIZED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    AUTHORIZATION_WITHDRAWN = "AUTHORIZATION_WITHDRAWN"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_BLOCKED = "AUTHORIZATION_BLOCKED"


class ConfirmAuthorizationOperatorAction(BaseModel):
    """Explicit operator sign-off recorded on every authorization journal row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: ConfirmAuthorizationAction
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
    def validate_fingerprint(self) -> "ConfirmAuthorizationOperatorAction":
        if confirm_authorization_operator_fingerprint(self) != self.action_fingerprint:
            raise ValueError("confirm authorization operator fingerprint mismatch")
        return self


class ConfirmAuthorizationActionEvidence(BaseModel):
    """One hash-chained row of the P9C authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^CFAA-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_CONFIRM_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^CFAA-[0-9a-f]{24}$")
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    candidate_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    operator_action: ConfirmAuthorizationOperatorAction
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    kis_path_allowed: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    transition_applied: Literal[False] = False
    rollback_executed: Literal[False] = False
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
    def validate_evidence(self) -> "ConfirmAuthorizationActionEvidence":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        fingerprint = confirm_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("confirm authorization action fingerprint mismatch")
        if self.action_id != "CFAA-" + fingerprint[:24]:
            raise ValueError("confirm authorization action ID mismatch")
        return self


class ConfirmRollbackAuthorizationEvidence(BaseModel):
    """Authorization outcome for one P9B confirm-rollback review candidate.

    ``CONFIRM_ROLLBACK_AUTHORIZED`` permits an operator to run the P8U
    ``CONFIRM_ROLLBACK`` action manually. P9C never applies it: ``transition_applied``
    stays false, ``rollback_executed`` stays false, and no ranking is replaced.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_CONFIRM_AUTHORIZATION_SCHEMA_VERSION
    status: ConfirmAuthorizationStatus
    lifecycle: ConfirmAuthorizationLifecycle
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    candidate_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    source_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    activation_state: RankingRolloutActivationState
    activation_output_mode: RankingRolloutOutputMode
    activation_binding_verified: bool
    approval_count: int = Field(ge=0)
    required_approval_count: int = Field(ge=1)
    approver_names: list[str]
    first_approved_at: datetime | None = None
    expires_at: datetime | None = None
    rejected_by: str | None = Field(default=None, max_length=120)
    withdrawn_by: str | None = Field(default=None, max_length=120)
    authorized_action: Literal["CONFIRM_ROLLBACK"] = "CONFIRM_ROLLBACK"
    authorized_from_state: Literal["ROLLBACK_REQUESTED"] = "ROLLBACK_REQUESTED"
    authorized_to_state: Literal["ROLLED_BACK"] = "ROLLED_BACK"
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    kis_path_allowed: Literal[False] = False
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    transition_applied: Literal[False] = False
    rollback_executed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("missing_inputs", "approver_names")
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
    def validate_evidence(self) -> "ConfirmRollbackAuthorizationEvidence":
        if self.authorized_action != AUTHORIZED_ACTION:
            raise ValueError("authorized_action must be the P8U CONFIRM_ROLLBACK action")
        if (
            self.authorized_from_state != AUTHORIZED_FROM_STATE
            or self.authorized_to_state != AUTHORIZED_TO_STATE
        ):
            raise ValueError("authorization must bind the P8U confirm transition states")
        if len(self.approver_names) != self.approval_count:
            raise ValueError("approver_names must match approval_count")
        if (self.first_approved_at is None) != (self.approval_count == 0):
            raise ValueError("first_approved_at required iff an approval exists")
        if (self.expires_at is None) != (self.first_approved_at is None):
            raise ValueError("expires_at required iff first_approved_at is set")

        if self.status is ConfirmAuthorizationStatus.CONFIRM_ROLLBACK_AUTHORIZED:
            if not self.activation_binding_verified:
                raise ValueError("authorized status requires a verified binding")
            if self.activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires ROLLBACK_REQUESTED activation")
            if self.activation_output_mode is not REQUIRED_ACTIVATION_OUTPUT_MODE:
                raise ValueError("authorized status requires LEGACY_ONLY output")
            if self.approval_count < self.required_approval_count:
                raise ValueError("authorized status requires the approval quorum")
            if self.lifecycle is not ConfirmAuthorizationLifecycle.AUTHORIZED:
                raise ValueError("authorized status requires an AUTHORIZED lifecycle")

        fingerprint = confirm_rollback_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("confirm rollback authorization fingerprint mismatch")
        if self.authorization_id != "CFAE-" + fingerprint[:24]:
            raise ValueError("confirm rollback authorization ID mismatch")
        return self


def approval_expires_at(first_approved_at: datetime, ttl_hours: int) -> datetime:
    return first_approved_at + timedelta(hours=ttl_hours)


def confirm_authorization_operator_fingerprint(
    value: ConfirmAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def confirm_authorization_action_fingerprint(
    value: ConfirmAuthorizationActionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", CANDIDATE_CONFIRM_AUTHORIZATION_SCHEMA_VERSION
    )
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def confirm_rollback_authorization_fingerprint(
    value: ConfirmRollbackAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", CANDIDATE_CONFIRM_AUTHORIZATION_SCHEMA_VERSION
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
