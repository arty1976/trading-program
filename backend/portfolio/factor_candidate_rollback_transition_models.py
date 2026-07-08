"""P9A REQUEST_ROLLBACK transition-apply evidence models.

P9A consumes a P8Z ``REQUEST_ROLLBACK_AUTHORIZED`` evidence and, after re-checking
the live P8U journal state, the CRAT / FSA / CRRG binding, the authorization TTL,
and the authorization journal itself, applies the P8U ``REQUEST_ROLLBACK``
transition **through the P8U machine only**.

``transition_applied`` is the one flag P9A may set true: it means the P8U journal
advanced ``SHADOW_ACTIVE -> ROLLBACK_REQUESTED`` (output mode ``LEGACY_ONLY``).
That is a state-machine record, not an executed rollback. ``rollback_executed``,
``rollback_execution_allowed``, every candidate-selection / ranking replacement
permission, and every order / OMS / KIS flag stay pinned false with
``network_calls`` == 0.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


CANDIDATE_ROLLBACK_TRANSITION_SCHEMA_VERSION = "p9a.v1"

APPLIED_ACTION = RankingActivationAction.REQUEST_ROLLBACK.value
APPLIED_FROM_STATE = RankingRolloutActivationState.SHADOW_ACTIVE.value
APPLIED_TO_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value

# The P8U journal must sit here before the transition and there after it.
REQUIRED_SOURCE_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
REQUIRED_SOURCE_OUTPUT_MODE = RankingRolloutOutputMode.DUAL_WRITE_SHADOW
RESULTING_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED
RESULTING_OUTPUT_MODE = RankingRolloutOutputMode.LEGACY_ONLY


class RollbackTransitionApplyStatus(StrEnum):
    ROLLBACK_REQUESTED_APPLIED = "ROLLBACK_REQUESTED_APPLIED"
    APPLY_BLOCKED = "APPLY_BLOCKED"


class RollbackTransitionApplyEvidence(BaseModel):
    """Outcome of applying (or refusing to apply) the P8U REQUEST_ROLLBACK step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_ROLLBACK_TRANSITION_SCHEMA_VERSION
    status: RollbackTransitionApplyStatus
    authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    source_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    applied_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    applier_operator_name: str = Field(min_length=1, max_length=120)
    approver_names: list[str] = Field(min_length=1)
    authorization_expires_at: datetime
    observed_activation_state: RankingRolloutActivationState
    observed_output_mode: RankingRolloutOutputMode
    resulting_activation_state: RankingRolloutActivationState | None = None
    resulting_output_mode: RankingRolloutOutputMode | None = None
    activation_binding_verified: bool
    authorization_still_authorized: bool
    authorization_within_ttl: bool
    transition_applied: bool
    applied_action: Literal["REQUEST_ROLLBACK"] = "REQUEST_ROLLBACK"
    applied_from_state: Literal["SHADOW_ACTIVE"] = "SHADOW_ACTIVE"
    applied_to_state: Literal["ROLLBACK_REQUESTED"] = "ROLLBACK_REQUESTED"
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    # No actual rollback is ever executed: the transition is a journal record.
    rollback_executed: Literal[False] = False
    rollback_execution_allowed: Literal[False] = False
    # No ranking is ever applied or replaced.
    ranking_application_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    adopted_ranking_authoritative: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    # No order / OMS / KIS path is ever touched.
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
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("applier_operator_name")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("applier_operator_name must not be blank")
        return value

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

    @field_validator("generated_at", "authorization_expires_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "RollbackTransitionApplyEvidence":
        if self.applied_action != APPLIED_ACTION:
            raise ValueError("applied_action must be the P8U REQUEST_ROLLBACK action")
        if (
            self.applied_from_state != APPLIED_FROM_STATE
            or self.applied_to_state != APPLIED_TO_STATE
        ):
            raise ValueError("apply evidence must bind the P8U rollback transition")

        applied = self.status is RollbackTransitionApplyStatus.ROLLBACK_REQUESTED_APPLIED
        if applied != self.transition_applied:
            raise ValueError("transition_applied must match the apply status")

        if applied:
            if self.applied_transition_id is None:
                raise ValueError("an applied transition needs its CRAT id")
            if not (
                self.activation_binding_verified
                and self.authorization_still_authorized
                and self.authorization_within_ttl
            ):
                raise ValueError("an applied transition needs every precondition met")
            if self.observed_activation_state is not REQUIRED_SOURCE_STATE:
                raise ValueError("apply requires an observed SHADOW_ACTIVE state")
            if self.observed_output_mode is not REQUIRED_SOURCE_OUTPUT_MODE:
                raise ValueError("apply requires an observed DUAL_WRITE_SHADOW mode")
            if self.resulting_activation_state is not RESULTING_STATE:
                raise ValueError("apply must result in ROLLBACK_REQUESTED")
            if self.resulting_output_mode is not RESULTING_OUTPUT_MODE:
                raise ValueError("apply must result in LEGACY_ONLY output")
            if self.applier_operator_name not in self.approver_names:
                raise ValueError("the applier must be one of the authorization approvers")
        else:
            if self.applied_transition_id is not None:
                raise ValueError("a blocked apply must not carry a transition id")
            if (
                self.resulting_activation_state is not None
                or self.resulting_output_mode is not None
            ):
                raise ValueError("a blocked apply has no resulting state")

        fingerprint = rollback_transition_apply_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("rollback transition apply fingerprint mismatch")
        if self.apply_id != "RTAE-" + fingerprint[:24]:
            raise ValueError("rollback transition apply ID mismatch")
        return self


class RollbackTransitionApplyResult(BaseModel):
    """The P9A evidence plus the P8U transition it appended, when it applied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: RollbackTransitionApplyEvidence
    transition: RankingRolloutActivationTransitionEvidence | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "RollbackTransitionApplyResult":
        if self.evidence.transition_applied != (self.transition is not None):
            raise ValueError("transition presence must match transition_applied")
        if self.transition is not None:
            if self.transition.transition_id != self.evidence.applied_transition_id:
                raise ValueError("applied transition id mismatch")
            if self.transition.action is not RankingActivationAction.REQUEST_ROLLBACK:
                raise ValueError("applied transition must be REQUEST_ROLLBACK")
        return self


def rollback_transition_apply_fingerprint(
    value: RollbackTransitionApplyEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_ROLLBACK_TRANSITION_SCHEMA_VERSION)
    for key in ("apply_id", "generated_at", "output_fingerprint"):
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
