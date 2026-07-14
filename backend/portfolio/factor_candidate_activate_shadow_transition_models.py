"""P9S ACTIVATE_SHADOW transition-apply evidence models.

P9S consumes a P9R ``SHADOW_ACTIVATION_AUTHORIZED`` (``SHAE``) evidence, replays the
``SHAA`` journal, fresh-reads P9Q (which re-reads P9O/P9P), verifies the live P8U
journal is still at the linked ``ARM_DRY_RUN`` head (``DRY_RUN_ARMED`` / ``DRY_RUN``),
and then applies exactly one P8U ``ACTIVATE_SHADOW`` transition through the existing
P8U machine.

Production governance is ``SINGLE_OPERATOR_TWO_STEP``: this system has exactly one
real decision-maker/operator, who performs INITIATE, waits out the cooldown, performs
CONFIRM, and then performs this apply. No second operator is requested, generated,
simulated, or inferred, and ``co_operator_action`` is never populated.

``transition_applied`` / ``activate_shadow_applied`` / ``shadow_activated`` /
``shadow_active`` may be true here. They mean only that the P8U journal advanced
``DRY_RUN_ARMED -> SHADOW_ACTIVE`` and that non-authoritative shadow output is
enabled. They never mean adopted-ranking authority, ranking replacement, candidate
replacement, target-weight replacement, or any order / OMS / KIS / broker path.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_ranking_activation_models import (
    ACTIVATION_OUTPUT_MODES,
    RankingActivationAction,
    RankingActivationGovernanceMode,
    RankingRolloutActivationState,
    RankingRolloutActivationTransitionEvidence,
    RankingRolloutOutputMode,
)


ACTIVATE_SHADOW_TRANSITION_APPLY_SCHEMA_VERSION = "p9s.v1"

APPLIED_ACTION = RankingActivationAction.ACTIVATE_SHADOW.value
APPLIED_FROM_STATE = RankingRolloutActivationState.DRY_RUN_ARMED.value
APPLIED_TO_STATE = RankingRolloutActivationState.SHADOW_ACTIVE.value

REQUIRED_SOURCE_STATE = RankingRolloutActivationState.DRY_RUN_ARMED
REQUIRED_SOURCE_OUTPUT_MODE = RankingRolloutOutputMode.DRY_RUN
REQUIRED_SOURCE_ACTION = RankingActivationAction.ARM_DRY_RUN
REQUIRED_PREVIOUS_ACTION = RankingActivationAction.RESET
REQUIRED_PREDECESSOR_ACTION = RankingActivationAction.CONFIRM_ROLLBACK

RESULTING_STATE = RankingRolloutActivationState.SHADOW_ACTIVE
RESULTING_OUTPUT_MODE = ACTIVATION_OUTPUT_MODES[RESULTING_STATE]

PRODUCTION_GOVERNANCE_MODE = RankingActivationGovernanceMode.SINGLE_OPERATOR_TWO_STEP
REQUIRED_REAL_OPERATOR_COUNT = 1
REQUIRED_AUTHORIZATION_ACTION_COUNT = 2

# Facts that stay false even after a successful ACTIVATE_SHADOW apply. SHADOW_ACTIVE
# enables non-authoritative shadow output and nothing else.
ACTIVATE_SHADOW_FALSE_FLAG_KEYS = (
    "rollout_started",
    "dual_write_capture_started",
    "capture_execution_started",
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

# The only four execution facts a successful P9S apply may assert.
ACTIVATE_SHADOW_APPLIED_FACT_KEYS = (
    "transition_applied",
    "activate_shadow_applied",
    "shadow_activated",
    "shadow_active",
)


class ShadowActivationTransitionApplyStatus(StrEnum):
    SHADOW_ACTIVATION_APPLIED = "SHADOW_ACTIVATION_APPLIED"
    SHADOW_ACTIVATION_APPLY_BLOCKED = "SHADOW_ACTIVATION_APPLY_BLOCKED"


class ShadowActivationTransitionApplyEvidence(BaseModel):
    """Outcome of applying, or refusing to apply, the P8U ACTIVATE_SHADOW step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    apply_id: str = Field(pattern=r"^SATE-[0-9a-f]{24}$")
    schema_version: str = ACTIVATE_SHADOW_TRANSITION_APPLY_SCHEMA_VERSION
    status: ShadowActivationTransitionApplyStatus
    governance_mode: RankingActivationGovernanceMode = PRODUCTION_GOVERNANCE_MODE
    required_real_operator_count: int = Field(
        default=REQUIRED_REAL_OPERATOR_COUNT, ge=1, le=1
    )
    required_authorization_action_count: int = Field(
        default=REQUIRED_AUTHORIZATION_ACTION_COUNT, ge=2, le=2
    )
    co_operator_required: bool = False
    evaluated_at: datetime
    applied_at: datetime | None = None

    authorization_id: str = Field(pattern=r"^SHAE-[0-9a-f]{24}$")
    authorization_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    initiate_action_id: str | None = Field(default=None, pattern=r"^SHAA-[0-9a-f]{24}$")
    initiate_action_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    confirm_action_id: str | None = Field(default=None, pattern=r"^SHAA-[0-9a-f]{24}$")
    confirm_action_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    designated_operator_principal_id: str = Field(min_length=1, max_length=120)
    apply_operator_principal_id: str = Field(min_length=1, max_length=120)
    apply_operator_display_name: str | None = Field(default=None, max_length=120)

    initiated_at: datetime | None = None
    earliest_confirm_at: datetime | None = None
    confirmed_at: datetime | None = None
    expires_at: datetime | None = None

    cooldown_satisfied: bool
    authorization_within_ttl: bool
    authorization_journal_replay_verified: bool
    same_principal_verified: bool
    authorization_still_authorized: bool
    readiness_verified: bool
    activation_binding_verified: bool
    source_state_ok: bool
    head_is_arm_dry_run: bool
    previous_is_reset: bool
    source_gate_verified: bool

    readiness_id: str = Field(pattern=r"^SARE-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_arm_dry_run_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    source_reset_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    applied_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    source_gate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    governance_proof_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )

    observed_pre_apply_state: RankingRolloutActivationState
    observed_pre_apply_output_mode: RankingRolloutOutputMode
    observed_pre_apply_head: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    resulting_activation_state: RankingRolloutActivationState | None = None
    resulting_output_mode: RankingRolloutOutputMode | None = None
    proposed_action: str = APPLIED_ACTION
    proposed_from_state: str = APPLIED_FROM_STATE
    proposed_to_state: str = APPLIED_TO_STATE

    transition_applied: bool = False
    activate_shadow_applied: bool = False
    shadow_activated: bool = False
    shadow_active: bool = False

    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str]
    network_calls: int = Field(default=0, ge=0, le=0)
    rollout_started: bool = False
    dual_write_capture_started: bool = False
    capture_execution_started: bool = False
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

    @field_validator(
        "applied_at", "initiated_at", "earliest_confirm_at", "confirmed_at", "expires_at"
    )
    @classmethod
    def require_optional_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("optional timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "ShadowActivationTransitionApplyEvidence":
        if self.network_calls != 0:
            raise ValueError("network_calls must be zero")
        for key in ACTIVATE_SHADOW_FALSE_FLAG_KEYS:
            if getattr(self, key) is not False:
                raise ValueError(f"P9S safety flag must be false: {key}")
        if self.governance_mode is not PRODUCTION_GOVERNANCE_MODE:
            raise ValueError("P9S production governance must be SINGLE_OPERATOR_TWO_STEP")
        if self.co_operator_required is not False:
            raise ValueError("P9S never requires a co-operator")
        if (
            self.proposed_action != APPLIED_ACTION
            or self.proposed_from_state != APPLIED_FROM_STATE
            or self.proposed_to_state != APPLIED_TO_STATE
        ):
            raise ValueError("P9S must bind DRY_RUN_ARMED -> SHADOW_ACTIVE")

        applied = self.status is ShadowActivationTransitionApplyStatus.SHADOW_ACTIVATION_APPLIED
        facts = tuple(getattr(self, key) for key in ACTIVATE_SHADOW_APPLIED_FACT_KEYS)
        if applied:
            if not all(facts):
                raise ValueError("applied status requires every apply fact true")
            if self.applied_transition_id is None:
                raise ValueError("applied status requires the appended CRAT")
            if self.applied_at is None:
                raise ValueError("applied status requires applied_at")
            if self.resulting_activation_state is not RESULTING_STATE:
                raise ValueError("applied status requires SHADOW_ACTIVE")
            if self.resulting_output_mode is not RESULTING_OUTPUT_MODE:
                raise ValueError("applied status requires DUAL_WRITE_SHADOW")
            if self.governance_proof_fingerprint is None:
                raise ValueError("applied status requires the governance proof")
            if (
                self.initiate_action_id is None
                or self.confirm_action_id is None
                or self.initiate_action_id == self.confirm_action_id
            ):
                raise ValueError("applied status requires two distinct P9R actions")
            if (
                self.initiate_action_fingerprint is None
                or self.confirm_action_fingerprint is None
                or self.initiate_action_fingerprint == self.confirm_action_fingerprint
            ):
                raise ValueError("applied status requires two distinct action fingerprints")
            if self.apply_operator_principal_id != self.designated_operator_principal_id:
                raise ValueError("the applier must be the designated operator principal")
            if not (
                self.cooldown_satisfied
                and self.authorization_within_ttl
                and self.authorization_journal_replay_verified
                and self.same_principal_verified
                and self.authorization_still_authorized
                and self.readiness_verified
                and self.activation_binding_verified
                and self.source_state_ok
                and self.head_is_arm_dry_run
                and self.previous_is_reset
                and self.source_gate_verified
            ):
                raise ValueError("applied status requires every source check verified")
            if (
                self.observed_pre_apply_state is not REQUIRED_SOURCE_STATE
                or self.observed_pre_apply_output_mode is not REQUIRED_SOURCE_OUTPUT_MODE
            ):
                raise ValueError("applied status requires a DRY_RUN_ARMED / DRY_RUN source")
            if (
                self.source_arm_dry_run_transition_id is None
                or self.observed_pre_apply_head != self.source_arm_dry_run_transition_id
            ):
                raise ValueError("applied status requires the linked ARM_DRY_RUN head")
        else:
            if any(facts):
                raise ValueError("blocked status requires every apply fact false")
            if self.applied_transition_id is not None:
                raise ValueError("blocked status cannot carry an applied CRAT")
            if self.applied_at is not None:
                raise ValueError("blocked status cannot carry applied_at")
            if (
                self.resulting_activation_state is not None
                or self.resulting_output_mode is not None
            ):
                raise ValueError("blocked status cannot carry a resulting state")

        fingerprint = activate_shadow_transition_apply_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("activate shadow transition apply fingerprint mismatch")
        if self.apply_id != "SATE-" + fingerprint[:24]:
            raise ValueError("activate shadow transition apply ID mismatch")
        return self


class ShadowActivationTransitionApplyResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: ShadowActivationTransitionApplyEvidence
    transition: RankingRolloutActivationTransitionEvidence | None = None


def activate_shadow_transition_apply_fingerprint(
    value: ShadowActivationTransitionApplyEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault(
        "schema_version", ACTIVATE_SHADOW_TRANSITION_APPLY_SCHEMA_VERSION
    )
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
