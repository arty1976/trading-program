"""P9I RESET transition-apply evidence models.

P9I consumes a P9H ``RESET_AUTHORIZED`` evidence, replays the P9H authorization
journal, re-checks the P9E close status, verifies the live P8U journal is still
``ROLLED_BACK`` / ``NONE`` at the P9D ``CONFIRM_ROLLBACK`` head, and then applies
the P8U ``RESET`` transition **through the P8U machine only**.

``transition_applied`` and ``reset_applied`` may be true here: they mean the P8U
journal advanced ``ROLLED_BACK -> DISABLED`` (output mode ``NONE``). They never
mean a system rollback was executed, a ranking was replaced, or an order / OMS /
KIS path was touched.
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


CANDIDATE_RESET_TRANSITION_SCHEMA_VERSION = "p9i.v1"

APPLIED_ACTION = RankingActivationAction.RESET.value
APPLIED_FROM_STATE = RankingRolloutActivationState.ROLLED_BACK.value
APPLIED_TO_STATE = RankingRolloutActivationState.DISABLED.value

REQUIRED_SOURCE_STATE = RankingRolloutActivationState.ROLLED_BACK
REQUIRED_SOURCE_OUTPUT_MODE = RankingRolloutOutputMode.NONE
REQUIRED_SOURCE_ACTION = RankingActivationAction.CONFIRM_ROLLBACK
RESULTING_STATE = RankingRolloutActivationState.DISABLED
RESULTING_OUTPUT_MODE = RankingRolloutOutputMode.NONE


class ResetTransitionApplyStatus(StrEnum):
    RESET_APPLIED = "RESET_APPLIED"
    RESET_APPLY_BLOCKED = "RESET_APPLY_BLOCKED"


class ResetTransitionApplyEvidence(BaseModel):
    """Outcome of applying, or refusing to apply, the P8U RESET step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_RESET_TRANSITION_SCHEMA_VERSION
    status: ResetTransitionApplyStatus
    authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    close_apply_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    close_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    source_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    current_activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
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
    close_still_closed: bool
    source_state_ok: bool
    head_is_confirm_rollback: bool
    applier_is_approver: bool
    transition_applied: bool
    reset_applied: bool
    applied_action: Literal["RESET"] = "RESET"
    applied_from_state: Literal["ROLLED_BACK"] = "ROLLED_BACK"
    applied_to_state: Literal["DISABLED"] = "DISABLED"
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0
    # No actual system rollback is ever executed.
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
    def validate_evidence(self) -> "ResetTransitionApplyEvidence":
        if self.applied_action != APPLIED_ACTION:
            raise ValueError("applied_action must be the P8U RESET action")
        if (
            self.applied_from_state != APPLIED_FROM_STATE
            or self.applied_to_state != APPLIED_TO_STATE
        ):
            raise ValueError("apply evidence must bind the P8U RESET transition")

        applied = self.status is ResetTransitionApplyStatus.RESET_APPLIED
        if applied != self.transition_applied or applied != self.reset_applied:
            raise ValueError("transition/reset applied flags must match the status")

        if applied:
            if self.applied_transition_id is None:
                raise ValueError("an applied RESET needs its CRAT id")
            if not (
                self.activation_binding_verified
                and self.authorization_still_authorized
                and self.authorization_within_ttl
                and self.close_still_closed
                and self.source_state_ok
                and self.head_is_confirm_rollback
                and self.applier_is_approver
            ):
                raise ValueError("an applied RESET needs every precondition met")
            if self.observed_activation_state is not REQUIRED_SOURCE_STATE:
                raise ValueError("RESET apply requires observed ROLLED_BACK")
            if self.observed_output_mode is not REQUIRED_SOURCE_OUTPUT_MODE:
                raise ValueError("RESET apply requires observed NONE output")
            if self.resulting_activation_state is not RESULTING_STATE:
                raise ValueError("RESET apply must result in DISABLED")
            if self.resulting_output_mode is not RESULTING_OUTPUT_MODE:
                raise ValueError("RESET apply must result in NONE output")
            if self.applier_operator_name not in self.approver_names:
                raise ValueError("the applier must be one of the P9H approvers")
        else:
            if self.applied_transition_id is not None:
                raise ValueError("a blocked RESET apply must not carry a transition id")
            if (
                self.resulting_activation_state is not None
                or self.resulting_output_mode is not None
            ):
                raise ValueError("a blocked RESET apply has no resulting state")

        fingerprint = reset_transition_apply_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("reset transition apply fingerprint mismatch")
        if self.apply_id != "RSTE-" + fingerprint[:24]:
            raise ValueError("reset transition apply ID mismatch")
        return self


class ResetTransitionApplyResult(BaseModel):
    """The P9I evidence plus the P8U transition it appended, when it applied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ResetTransitionApplyEvidence
    transition: RankingRolloutActivationTransitionEvidence | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "ResetTransitionApplyResult":
        if self.evidence.transition_applied != (self.transition is not None):
            raise ValueError("transition presence must match transition_applied")
        if self.transition is not None:
            if self.transition.transition_id != self.evidence.applied_transition_id:
                raise ValueError("applied transition id mismatch")
            if self.transition.action is not RankingActivationAction.RESET:
                raise ValueError("applied transition must be RESET")
        return self


def reset_transition_apply_fingerprint(
    value: ResetTransitionApplyEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_RESET_TRANSITION_SCHEMA_VERSION)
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
