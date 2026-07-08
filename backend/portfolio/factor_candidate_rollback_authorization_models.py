"""P8Z REQUEST_ROLLBACK authorization gate evidence models.

P8Z consumes a P8Y ``RankingRollbackReviewCandidate`` (``ROLLBACK_REVIEW_CANDIDATE``)
and runs a two-operator authorization lifecycle over an append-only, hash-chained
journal::

    PENDING -> PARTIALLY_APPROVED -> AUTHORIZED
            \\-> REJECTED   \\-> WITHDRAWN   (+ time-derived EXPIRED)

Reaching ``REQUEST_ROLLBACK_AUTHORIZED`` means an operator *may now manually run*
the P8U ``REQUEST_ROLLBACK`` action. P8Z itself never applies that transition:
``transition_applied`` and ``rollback_executed`` are pinned false, as are
``rollback_execution_allowed`` and every ranking-replacement permission.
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


CANDIDATE_ROLLBACK_AUTHORIZATION_SCHEMA_VERSION = "p8z.v1"

# Two distinct operators must approve before a rollback request is authorized.
REQUIRED_APPROVAL_COUNT = 2
DEFAULT_APPROVAL_TTL_HOURS = 24

# The P8U action a successful authorization permits an operator to run manually.
AUTHORIZED_ACTION = RankingActivationAction.REQUEST_ROLLBACK.value
AUTHORIZED_FROM_STATE = RankingRolloutActivationState.SHADOW_ACTIVE.value
AUTHORIZED_TO_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value

# The P8U journal must currently sit in exactly this state for REQUEST_ROLLBACK
# to be a legal next transition.
REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
REQUIRED_ACTIVATION_OUTPUT_MODE = RankingRolloutOutputMode.DUAL_WRITE_SHADOW


class RollbackAuthorizationAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class RollbackAuthorizationLifecycle(StrEnum):
    """Journal-replayed lifecycle; expiry is derived separately from ``now``."""

    PENDING = "PENDING"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


# Lifecycles that accept no further journal actions at all.
TERMINAL_LIFECYCLES = (
    RollbackAuthorizationLifecycle.REJECTED,
    RollbackAuthorizationLifecycle.WITHDRAWN,
)


class RollbackAuthorizationStatus(StrEnum):
    REQUEST_ROLLBACK_AUTHORIZED = "REQUEST_ROLLBACK_AUTHORIZED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    AUTHORIZATION_WITHDRAWN = "AUTHORIZATION_WITHDRAWN"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_BLOCKED = "AUTHORIZATION_BLOCKED"


class RollbackAuthorizationOperatorAction(BaseModel):
    """Explicit operator sign-off recorded on every authorization journal row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: RollbackAuthorizationAction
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
    def validate_fingerprint(self) -> "RollbackAuthorizationOperatorAction":
        if rollback_authorization_operator_fingerprint(self) != self.action_fingerprint:
            raise ValueError("rollback authorization operator fingerprint mismatch")
        return self


class RollbackAuthorizationActionEvidence(BaseModel):
    """One hash-chained row of the P8Z authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^RBAA-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_ROLLBACK_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^RBAA-[0-9a-f]{24}$")
    candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    candidate_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    operator_action: RollbackAuthorizationOperatorAction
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
    def validate_evidence(self) -> "RollbackAuthorizationActionEvidence":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        fingerprint = rollback_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("rollback authorization action fingerprint mismatch")
        if self.action_id != "RBAA-" + fingerprint[:24]:
            raise ValueError("rollback authorization action ID mismatch")
        return self


class RequestRollbackAuthorizationEvidence(BaseModel):
    """Authorization outcome for one P8Y rollback review candidate.

    ``REQUEST_ROLLBACK_AUTHORIZED`` permits an operator to run the P8U
    ``REQUEST_ROLLBACK`` action manually. P8Z never applies it: ``transition_applied``
    stays false, ``rollback_executed`` stays false, and no ranking is replaced.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_ROLLBACK_AUTHORIZATION_SCHEMA_VERSION
    status: RollbackAuthorizationStatus
    lifecycle: RollbackAuthorizationLifecycle
    candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    candidate_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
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
    authorized_action: Literal["REQUEST_ROLLBACK"] = "REQUEST_ROLLBACK"
    authorized_from_state: Literal["SHADOW_ACTIVE"] = "SHADOW_ACTIVE"
    authorized_to_state: Literal["ROLLBACK_REQUESTED"] = "ROLLBACK_REQUESTED"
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
    def validate_evidence(self) -> "RequestRollbackAuthorizationEvidence":
        if self.authorized_action != AUTHORIZED_ACTION:
            raise ValueError("authorized_action must be the P8U REQUEST_ROLLBACK action")
        if (
            self.authorized_from_state != AUTHORIZED_FROM_STATE
            or self.authorized_to_state != AUTHORIZED_TO_STATE
        ):
            raise ValueError("authorization must bind the P8U rollback transition states")
        if len(self.approver_names) != self.approval_count:
            raise ValueError("approver_names must match approval_count")
        if (self.first_approved_at is None) != (self.approval_count == 0):
            raise ValueError("first_approved_at required iff an approval exists")
        if (self.expires_at is None) != (self.first_approved_at is None):
            raise ValueError("expires_at required iff first_approved_at is set")

        # An authorized rollback request needs a verified activation binding, a
        # shadow-active journal, and the full distinct-approver quorum.
        if self.status is RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED:
            if not self.activation_binding_verified:
                raise ValueError("authorized status requires a verified binding")
            if self.activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires SHADOW_ACTIVE activation")
            if self.activation_output_mode is not REQUIRED_ACTIVATION_OUTPUT_MODE:
                raise ValueError("authorized status requires DUAL_WRITE_SHADOW output")
            if self.approval_count < self.required_approval_count:
                raise ValueError("authorized status requires the approval quorum")
            if self.lifecycle is not RollbackAuthorizationLifecycle.AUTHORIZED:
                raise ValueError("authorized status requires an AUTHORIZED lifecycle")

        fingerprint = request_rollback_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("request rollback authorization fingerprint mismatch")
        if self.authorization_id != "RRAE-" + fingerprint[:24]:
            raise ValueError("request rollback authorization ID mismatch")
        return self


def approval_expires_at(first_approved_at: datetime, ttl_hours: int) -> datetime:
    return first_approved_at + timedelta(hours=ttl_hours)


def rollback_authorization_operator_fingerprint(
    value: RollbackAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def rollback_authorization_action_fingerprint(
    value: RollbackAuthorizationActionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", CANDIDATE_ROLLBACK_AUTHORIZATION_SCHEMA_VERSION
    )
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def request_rollback_authorization_fingerprint(
    value: RequestRollbackAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", CANDIDATE_ROLLBACK_AUTHORIZATION_SCHEMA_VERSION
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
