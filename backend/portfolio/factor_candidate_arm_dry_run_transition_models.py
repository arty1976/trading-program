"""P9N ARM_DRY_RUN transition-apply evidence models.

P9N consumes a P9M ``NEW_ROLLOUT_START_AUTHORIZED`` evidence, replays the P9M
authorization journal, fresh-reads P9L readiness, verifies the live P8U journal is
still at the P9I ``RESET`` head (``DISABLED`` / ``NONE``), and then applies exactly
one P8U ``ARM_DRY_RUN`` transition through the existing P8U machine.

``transition_applied`` and ``arm_dry_run_applied`` may be true here: they only
mean the P8U journal advanced ``DISABLED -> DRY_RUN_ARMED``. They never mean
shadow activation, adopted-ranking authority, ranking replacement, target-weight
replacement, rollout start, or any order / OMS / KIS / broker path.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


ARM_DRY_RUN_TRANSITION_APPLY_SCHEMA_VERSION = "p9n.v1"

APPLIED_ACTION = RankingActivationAction.ARM_DRY_RUN.value
APPLIED_FROM_STATE = RankingRolloutActivationState.DISABLED.value
APPLIED_TO_STATE = RankingRolloutActivationState.DRY_RUN_ARMED.value

REQUIRED_SOURCE_STATE = RankingRolloutActivationState.DISABLED
REQUIRED_SOURCE_OUTPUT_MODE = RankingRolloutOutputMode.NONE
REQUIRED_SOURCE_ACTION = RankingActivationAction.RESET
REQUIRED_PREVIOUS_ACTION = RankingActivationAction.CONFIRM_ROLLBACK
RESULTING_STATE = RankingRolloutActivationState.DRY_RUN_ARMED
RESULTING_OUTPUT_MODE = ACTIVATION_OUTPUT_MODES[RESULTING_STATE]


class ArmDryRunTransitionApplyStatus(StrEnum):
    ARM_DRY_RUN_APPLIED = "ARM_DRY_RUN_APPLIED"
    ARM_DRY_RUN_APPLY_BLOCKED = "ARM_DRY_RUN_APPLY_BLOCKED"


class ArmDryRunTransitionApplyEvidence(BaseModel):
    """Outcome of applying, or refusing to apply, the P8U ARM_DRY_RUN step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^ADTE-[0-9a-f]{24}$")
    schema_version: str = ARM_DRY_RUN_TRANSITION_APPLY_SCHEMA_VERSION
    status: ArmDryRunTransitionApplyStatus
    evaluated_at: datetime
    applied_at: datetime | None = None
    applier_operator_name: str = Field(min_length=1, max_length=120)

    authorization_id: str = Field(pattern=r"^NSAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_id: str = Field(pattern=r"^NRRE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reset_apply_id: str = Field(pattern=r"^RSTE-[0-9a-f]{24}$")
    reset_authorization_id: str = Field(pattern=r"^RSAE-[0-9a-f]{24}$")
    rollback_close_id: str = Field(pattern=r"^CTAE-[0-9a-f]{24}$")
    confirm_authorization_id: str = Field(pattern=r"^CFAE-[0-9a-f]{24}$")
    confirm_candidate_id: str = Field(pattern=r"^CRCC-[0-9a-f]{24}$")
    rollback_apply_id: str = Field(pattern=r"^RTAE-[0-9a-f]{24}$")
    request_authorization_id: str = Field(pattern=r"^RRAE-[0-9a-f]{24}$")
    monitoring_candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")

    source_reset_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    source_confirm_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    observed_pre_apply_head: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    applied_transition_id: str | None = Field(default=None, pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    observed_pre_apply_state: RankingRolloutActivationState
    observed_pre_apply_output_mode: RankingRolloutOutputMode
    resulting_activation_state: RankingRolloutActivationState | None = None
    resulting_output_mode: RankingRolloutOutputMode | None = None

    proposed_action: Literal["ARM_DRY_RUN"] = "ARM_DRY_RUN"
    proposed_from_state: Literal["DISABLED"] = "DISABLED"
    proposed_to_state: Literal["DRY_RUN_ARMED"] = "DRY_RUN_ARMED"

    authorization_still_authorized: bool
    authorization_within_ttl: bool
    authorization_journal_replay_verified: bool
    readiness_verified: bool
    activation_binding_verified: bool
    lineage_verified: bool
    source_state_ok: bool
    head_is_reset: bool
    previous_is_confirm_rollback: bool
    source_gate_verified: bool
    applier_is_approver: bool

    transition_applied: bool
    arm_dry_run_applied: bool
    dry_run_armed: bool
    approver_ids: list[str]
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: Literal[0] = 0

    rollout_started: Literal[False] = False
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

    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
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

    @field_validator("applied_at")
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("applied_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "ArmDryRunTransitionApplyEvidence":
        if self.proposed_action != APPLIED_ACTION:
            raise ValueError("proposed_action must be the P8U ARM_DRY_RUN action")
        if (
            self.proposed_from_state != APPLIED_FROM_STATE
            or self.proposed_to_state != APPLIED_TO_STATE
        ):
            raise ValueError("apply evidence must bind the P8U ARM_DRY_RUN transition")

        applied = self.status is ArmDryRunTransitionApplyStatus.ARM_DRY_RUN_APPLIED
        if applied != self.transition_applied:
            raise ValueError("transition_applied must match the status")
        if applied != self.arm_dry_run_applied or applied != self.dry_run_armed:
            raise ValueError("ARM_DRY_RUN flags must match the status")

        if applied:
            if self.applied_at is None:
                raise ValueError("an applied ARM_DRY_RUN needs applied_at")
            if self.applied_transition_id is None:
                raise ValueError("an applied ARM_DRY_RUN needs its CRAT id")
            if not (
                self.authorization_still_authorized
                and self.authorization_within_ttl
                and self.authorization_journal_replay_verified
                and self.readiness_verified
                and self.activation_binding_verified
                and self.lineage_verified
                and self.source_state_ok
                and self.head_is_reset
                and self.previous_is_confirm_rollback
                and self.source_gate_verified
                and self.applier_is_approver
            ):
                raise ValueError("an applied ARM_DRY_RUN needs every precondition met")
            if self.observed_pre_apply_state is not REQUIRED_SOURCE_STATE:
                raise ValueError("ARM_DRY_RUN apply requires observed DISABLED")
            if self.observed_pre_apply_output_mode is not REQUIRED_SOURCE_OUTPUT_MODE:
                raise ValueError("ARM_DRY_RUN apply requires observed NONE output")
            if self.resulting_activation_state is not RESULTING_STATE:
                raise ValueError("ARM_DRY_RUN apply must result in DRY_RUN_ARMED")
            if self.resulting_output_mode is not RESULTING_OUTPUT_MODE:
                raise ValueError("ARM_DRY_RUN apply must result in the P8U output mode")
            if self.applier_operator_name not in self.approver_ids:
                raise ValueError("the applier must be one of the P9M approvers")
        else:
            if self.applied_at is not None:
                raise ValueError("a blocked ARM_DRY_RUN apply has no applied_at")
            if self.applied_transition_id is not None:
                raise ValueError("a blocked ARM_DRY_RUN apply must not carry a CRAT id")
            if (
                self.resulting_activation_state is not None
                or self.resulting_output_mode is not None
            ):
                raise ValueError("a blocked ARM_DRY_RUN apply has no resulting state")

        fingerprint = arm_dry_run_transition_apply_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("ARM_DRY_RUN transition apply fingerprint mismatch")
        if self.apply_id != "ADTE-" + fingerprint[:24]:
            raise ValueError("ARM_DRY_RUN transition apply ID mismatch")
        return self


class ArmDryRunTransitionApplyResult(BaseModel):
    """The P9N evidence plus the P8U transition it appended, when it applied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ArmDryRunTransitionApplyEvidence
    transition: RankingRolloutActivationTransitionEvidence | None = None

    @model_validator(mode="after")
    def validate_result(self) -> "ArmDryRunTransitionApplyResult":
        if self.evidence.transition_applied != (self.transition is not None):
            raise ValueError("transition presence must match transition_applied")
        if self.transition is not None:
            if self.transition.transition_id != self.evidence.applied_transition_id:
                raise ValueError("applied transition id mismatch")
            if self.transition.action is not RankingActivationAction.ARM_DRY_RUN:
                raise ValueError("applied transition must be ARM_DRY_RUN")
        return self


def arm_dry_run_transition_apply_fingerprint(
    value: ArmDryRunTransitionApplyEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", ARM_DRY_RUN_TRANSITION_APPLY_SCHEMA_VERSION)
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
