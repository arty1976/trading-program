"""P8U candidate-ranking rollout activation state-machine evidence models.

P8U consumes P8T ``RANKING_ROLLOUT_READY_CANDIDATE`` promotion-gate evidence and
manages a five-state rollout activation state machine::

    DISABLED -> DRY_RUN_ARMED -> SHADOW_ACTIVE -> ROLLBACK_REQUESTED -> ROLLED_BACK

Every state change is recorded as an append-only, hash-chained transition
evidence row. The machine only ever authorises dry-run output or legacy/adopted
dual-write shadow output: the legacy ranking stays authoritative in every state,
actual P5C candidate selection replacement is forbidden
(``candidate_selection_replacement_allowed`` is pinned false), and rollback is a
state-transition evidence record, never an executed rollback. Arming and shadow
activation require an explicit operator final-activation action; shadow
activation additionally requires a distinct co-signing operator.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint


CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION = "p8u.v1"


class RankingRolloutActivationState(StrEnum):
    DISABLED = "DISABLED"
    DRY_RUN_ARMED = "DRY_RUN_ARMED"
    SHADOW_ACTIVE = "SHADOW_ACTIVE"
    ROLLBACK_REQUESTED = "ROLLBACK_REQUESTED"
    ROLLED_BACK = "ROLLED_BACK"


class RankingRolloutOutputMode(StrEnum):
    """Only non-authoritative output modes exist; there is no LIVE mode."""

    NONE = "NONE"
    DRY_RUN = "DRY_RUN"
    DUAL_WRITE_SHADOW = "DUAL_WRITE_SHADOW"
    LEGACY_ONLY = "LEGACY_ONLY"


class RankingActivationAction(StrEnum):
    ARM_DRY_RUN = "ARM_DRY_RUN"
    ACTIVATE_SHADOW = "ACTIVATE_SHADOW"
    DISARM = "DISARM"
    REQUEST_ROLLBACK = "REQUEST_ROLLBACK"
    CONFIRM_ROLLBACK = "CONFIRM_ROLLBACK"
    RESET = "RESET"


INITIAL_ACTIVATION_STATE = RankingRolloutActivationState.DISABLED

# action -> (from_state, to_state); any pair not listed here is forbidden.
ALLOWED_ACTIVATION_TRANSITIONS: dict[
    RankingActivationAction,
    tuple[RankingRolloutActivationState, RankingRolloutActivationState],
] = {
    RankingActivationAction.ARM_DRY_RUN: (
        RankingRolloutActivationState.DISABLED,
        RankingRolloutActivationState.DRY_RUN_ARMED,
    ),
    RankingActivationAction.ACTIVATE_SHADOW: (
        RankingRolloutActivationState.DRY_RUN_ARMED,
        RankingRolloutActivationState.SHADOW_ACTIVE,
    ),
    RankingActivationAction.DISARM: (
        RankingRolloutActivationState.DRY_RUN_ARMED,
        RankingRolloutActivationState.DISABLED,
    ),
    RankingActivationAction.REQUEST_ROLLBACK: (
        RankingRolloutActivationState.SHADOW_ACTIVE,
        RankingRolloutActivationState.ROLLBACK_REQUESTED,
    ),
    RankingActivationAction.CONFIRM_ROLLBACK: (
        RankingRolloutActivationState.ROLLBACK_REQUESTED,
        RankingRolloutActivationState.ROLLED_BACK,
    ),
    RankingActivationAction.RESET: (
        RankingRolloutActivationState.ROLLED_BACK,
        RankingRolloutActivationState.DISABLED,
    ),
}

ACTIVATION_OUTPUT_MODES: dict[RankingRolloutActivationState, RankingRolloutOutputMode] = {
    RankingRolloutActivationState.DISABLED: RankingRolloutOutputMode.NONE,
    RankingRolloutActivationState.DRY_RUN_ARMED: RankingRolloutOutputMode.DRY_RUN,
    RankingRolloutActivationState.SHADOW_ACTIVE: RankingRolloutOutputMode.DUAL_WRITE_SHADOW,
    RankingRolloutActivationState.ROLLBACK_REQUESTED: RankingRolloutOutputMode.LEGACY_ONLY,
    RankingRolloutActivationState.ROLLED_BACK: RankingRolloutOutputMode.NONE,
}

# Actions that require a P8T RANKING_ROLLOUT_READY_CANDIDATE promotion gate.
GATE_REQUIRED_ACTIONS = (
    RankingActivationAction.ARM_DRY_RUN,
    RankingActivationAction.ACTIVATE_SHADOW,
)

# Actions that require a distinct co-signing operator (final activation).
DUAL_OPERATOR_ACTIONS = (RankingActivationAction.ACTIVATE_SHADOW,)


class RankingActivationOperatorAction(BaseModel):
    """Explicit operator sign-off recorded on every state transition."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    action: RankingActivationAction
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    approved_at: datetime
    action_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator text fields must not be blank")
        return value

    @field_validator("approved_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("approved_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "RankingActivationOperatorAction":
        if ranking_activation_operator_fingerprint(self) != self.action_fingerprint:
            raise ValueError("ranking activation operator action fingerprint mismatch")
        return self


class RankingRolloutActivationTransitionEvidence(BaseModel):
    """One hash-chained state transition of the rollout activation machine."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION
    sequence_index: int = Field(ge=0)
    previous_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    action: RankingActivationAction
    from_state: RankingRolloutActivationState
    to_state: RankingRolloutActivationState
    output_mode: RankingRolloutOutputMode
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    operator_action: RankingActivationOperatorAction
    co_operator_action: RankingActivationOperatorAction | None = None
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
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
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
    def validate_evidence(self) -> "RankingRolloutActivationTransitionEvidence":
        expected = ALLOWED_ACTIVATION_TRANSITIONS.get(self.action)
        if expected is None or expected != (self.from_state, self.to_state):
            raise ValueError("ranking activation transition not allowed")
        if self.output_mode is not ACTIVATION_OUTPUT_MODES[self.to_state]:
            raise ValueError("ranking activation output mode mismatch")
        if (self.sequence_index == 0) != (self.previous_transition_id is None):
            raise ValueError(
                "previous_transition_id required iff sequence_index > 0"
            )
        if self.operator_action.action is not self.action:
            raise ValueError("operator action does not match transition action")
        if self.co_operator_action is not None:
            if self.co_operator_action.action is not self.action:
                raise ValueError("co-operator action does not match transition action")
            if self.co_operator_action.operator_name == self.operator_action.operator_name:
                raise ValueError("co-operator must be a distinct operator")
        if self.action in DUAL_OPERATOR_ACTIONS and self.co_operator_action is None:
            raise ValueError("final activation requires a co-signing operator")
        if self.action in GATE_REQUIRED_ACTIONS and (
            self.source_gate_id is None or self.source_gate_fingerprint is None
        ):
            raise ValueError("gate-required action missing P8T promotion gate binding")
        fingerprint = ranking_activation_transition_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("ranking activation transition fingerprint mismatch")
        if self.transition_id != "CRAT-" + fingerprint[:24]:
            raise ValueError("ranking activation transition ID mismatch")
        return self


def ranking_activation_operator_fingerprint(
    value: RankingActivationOperatorAction | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("action_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def ranking_activation_transition_fingerprint(
    value: RankingRolloutActivationTransitionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_RANKING_ACTIVATION_SCHEMA_VERSION)
    for key in ("transition_id", "generated_at", "output_fingerprint"):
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
