"""P9H RESET authorization gate evidence models.

P9H is the RESET-side equivalent of P8Z (REQUEST_ROLLBACK) and P9C
(CONFIRM_ROLLBACK). After the rollback chain is cleanly closed, it runs a
two-operator authorization lifecycle over an append-only, hash-chained journal::

    PENDING -> PARTIALLY_APPROVED -> AUTHORIZED
            \\-> REJECTED   \\-> WITHDRAWN   (+ time-derived EXPIRED)

Reaching ``RESET_AUTHORIZED`` means an operator *may now manually run* the P8U
``RESET`` action (``ROLLED_BACK -> DISABLED``) to prepare a new factor-ranking
rollout. P9H itself never applies that transition, never appends to the P8U
journal, and never executes a rollback: ``transition_applied``, ``reset_applied``
and ``rollback_executed`` are pinned false, as are every ranking-replacement and
order / OMS / KIS / broker permission, with ``network_calls`` == 0.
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


CANDIDATE_RESET_AUTHORIZATION_SCHEMA_VERSION = "p9h.v1"

# Two distinct operators must approve before a reset is authorized.
REQUIRED_APPROVAL_COUNT = 2
DEFAULT_APPROVAL_TTL_HOURS = 24

# The P8U action a successful authorization permits an operator to run manually.
AUTHORIZED_ACTION = RankingActivationAction.RESET.value
AUTHORIZED_FROM_STATE = RankingRolloutActivationState.ROLLED_BACK.value
AUTHORIZED_TO_STATE = RankingRolloutActivationState.DISABLED.value

# The P8U journal must currently sit here for RESET to be a legal next transition.
REQUIRED_ACTIVATION_STATE = RankingRolloutActivationState.ROLLED_BACK
REQUIRED_ACTIVATION_OUTPUT_MODE = RankingRolloutOutputMode.NONE

# Flags that must stay false everywhere in a P9H payload.
RESET_FALSE_FLAG_KEYS = (
    "reset_applied",
    "transition_applied",
    "rollback_executed",
    "rollback_execution_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
)


class ResetAuthorizationAction(StrEnum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    WITHDRAW = "WITHDRAW"


class ResetAuthorizationLifecycle(StrEnum):
    """Journal-replayed lifecycle; expiry is derived separately from ``now``."""

    PENDING = "PENDING"
    PARTIALLY_APPROVED = "PARTIALLY_APPROVED"
    AUTHORIZED = "AUTHORIZED"
    REJECTED = "REJECTED"
    WITHDRAWN = "WITHDRAWN"


TERMINAL_LIFECYCLES = (
    ResetAuthorizationLifecycle.REJECTED,
    ResetAuthorizationLifecycle.WITHDRAWN,
)


class ResetAuthorizationStatus(StrEnum):
    RESET_AUTHORIZED = "RESET_AUTHORIZED"
    AUTHORIZATION_PENDING = "AUTHORIZATION_PENDING"
    AUTHORIZATION_PARTIALLY_APPROVED = "AUTHORIZATION_PARTIALLY_APPROVED"
    AUTHORIZATION_REJECTED = "AUTHORIZATION_REJECTED"
    AUTHORIZATION_WITHDRAWN = "AUTHORIZATION_WITHDRAWN"
    AUTHORIZATION_EXPIRED = "AUTHORIZATION_EXPIRED"
    AUTHORIZATION_BLOCKED = "AUTHORIZATION_BLOCKED"


class ResetAuthorizationOperatorAction(BaseModel):
    """Explicit operator sign-off recorded on every authorization journal row."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: ResetAuthorizationAction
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
    def validate_fingerprint(self) -> "ResetAuthorizationOperatorAction":
        if reset_authorization_operator_fingerprint(self) != self.action_fingerprint:
            raise ValueError("reset authorization operator fingerprint mismatch")
        return self


class ResetAuthorizationActionEvidence(BaseModel):
    """One hash-chained row of the P9H authorization journal."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action_id: str = Field(pattern=r"^RSAA-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_RESET_AUTHORIZATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_action_id: str | None = Field(default=None, pattern=r"^RSAA-[0-9a-f]{24}$")
    close_apply_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    close_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    operator_action: ResetAuthorizationOperatorAction
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    reset_applied: Literal[False] = False
    transition_applied: Literal[False] = False
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    target_order_path_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    broker_order_allowed: Literal[False] = False
    kis_path_allowed: Literal[False] = False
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
    def validate_evidence(self) -> "ResetAuthorizationActionEvidence":
        if (self.sequence_index == 0) != (self.previous_action_id is None):
            raise ValueError("previous_action_id required iff sequence_index > 0")
        fingerprint = reset_authorization_action_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("reset authorization action fingerprint mismatch")
        if self.action_id != "RSAA-" + fingerprint[:24]:
            raise ValueError("reset authorization action ID mismatch")
        return self


class ResetAuthorizationEvidence(BaseModel):
    """Authorization outcome for one cleanly-closed rollback chain.

    ``RESET_AUTHORIZED`` permits an operator to run the P8U ``RESET`` action
    manually (``ROLLED_BACK -> DISABLED``). P9H never applies it:
    ``transition_applied``, ``reset_applied`` and ``rollback_executed`` stay false,
    and no ranking is replaced.

    ``close_apply_id`` is the P9E rollback-chain close evidence id; because P9E
    persists the P9D ``CTAE`` apply evidence verbatim, it is *also* the P9D CTAE id.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_RESET_AUTHORIZATION_SCHEMA_VERSION
    status: ResetAuthorizationStatus
    lifecycle: ResetAuthorizationLifecycle
    # -- rollback-chain carry-through --------------------------------------
    close_apply_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")  # P9E close / P9D CTAE
    close_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")  # P9C
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")  # P9B
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")  # P9A
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")  # P8Z
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")  # P8Y
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")  # P8X
    source_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    current_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    # ---------------------------------------------------------------------
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    proposed_action: Literal["RESET"] = "RESET"
    from_state: Literal["ROLLED_BACK"] = "ROLLED_BACK"
    to_state: Literal["DISABLED"] = "DISABLED"
    approval_count: int = Field(ge=0)
    required_approvals: int = Field(ge=1)
    approver_ids: list[str]
    first_approved_at: datetime | None = None
    expires_at: datetime | None = None
    rejected_by: str | None = Field(default=None, max_length=120)
    withdrawn_by: str | None = Field(default=None, max_length=120)
    activation_binding_verified: bool
    chain_close_verified: bool
    reset_authorized: bool
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    reset_applied: Literal[False] = False
    transition_applied: Literal[False] = False
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    target_order_path_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    broker_order_allowed: Literal[False] = False
    kis_path_allowed: Literal[False] = False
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

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "ResetAuthorizationEvidence":
        if self.proposed_action != AUTHORIZED_ACTION:
            raise ValueError("proposed_action must be the P8U RESET action")
        if self.from_state != AUTHORIZED_FROM_STATE or self.to_state != AUTHORIZED_TO_STATE:
            raise ValueError("authorization must bind the P8U RESET transition states")
        if len(self.approver_ids) != self.approval_count:
            raise ValueError("approver_ids must match approval_count")
        if (self.first_approved_at is None) != (self.approval_count == 0):
            raise ValueError("first_approved_at required iff an approval exists")
        if (self.expires_at is None) != (self.first_approved_at is None):
            raise ValueError("expires_at required iff first_approved_at is set")

        authorized = self.status is ResetAuthorizationStatus.RESET_AUTHORIZED
        if authorized != self.reset_authorized:
            raise ValueError("reset_authorized must match the RESET_AUTHORIZED status")
        if authorized:
            if not (self.activation_binding_verified and self.chain_close_verified):
                raise ValueError("authorized status requires verified binding and close")
            if self.observed_activation_state is not REQUIRED_ACTIVATION_STATE:
                raise ValueError("authorized status requires ROLLED_BACK activation")
            if self.observed_output_mode is not REQUIRED_ACTIVATION_OUTPUT_MODE:
                raise ValueError("authorized status requires NONE output mode")
            if self.approval_count < self.required_approvals:
                raise ValueError("authorized status requires the approval quorum")
            if self.lifecycle is not ResetAuthorizationLifecycle.AUTHORIZED:
                raise ValueError("authorized status requires an AUTHORIZED lifecycle")

        fingerprint = reset_authorization_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("reset authorization fingerprint mismatch")
        if self.authorization_id != "RSAE-" + fingerprint[:24]:
            raise ValueError("reset authorization ID mismatch")
        return self


def approval_expires_at(first_approved_at: datetime, ttl_hours: int) -> datetime:
    return first_approved_at + timedelta(hours=ttl_hours)


def reset_authorization_operator_fingerprint(
    value: ResetAuthorizationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def reset_authorization_action_fingerprint(
    value: ResetAuthorizationActionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_RESET_AUTHORIZATION_SCHEMA_VERSION)
    for key in ("action_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def reset_authorization_fingerprint(
    value: ResetAuthorizationEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_RESET_AUTHORIZATION_SCHEMA_VERSION)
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
