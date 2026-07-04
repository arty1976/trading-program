"""P8Q candidate-scoring canary and rollback design evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayStatus,
)


CANDIDATE_SCORING_CANARY_SCHEMA_VERSION = "p8q.v1"

REQUIRED_ROLLBACK_METRICS = (
    "daily_churn_ratio",
    "max_rank_delta",
    "multiple_active_adoptions_detected",
    "no_submit_flag_violation",
    "operator_rejected",
    "replay_parity_failed",
    "sector_shift_count",
    "top_n_drift_ratio",
    "top_n_overlap_ratio",
)

REQUIRED_FINAL_SAFETY_GATE_CHECKS = (
    "active_adoption_singleton_check",
    "daily_replay_parity_check",
    "drift_threshold_check",
    "dual_run_enabled_check",
    "kis_oms_network_disabled_check",
    "legacy_fallback_check",
    "no_submit_flag_check",
    "operator_approval_check",
    "p8p_source_fingerprint_check",
    "policy_fingerprint_check",
    "rollback_path_check",
)

REQUIRED_AUDIT_REQUIREMENTS = (
    "all_generated_fingerprints_recorded",
    "daily_churn_recorded",
    "daily_rank_delta_recorded",
    "daily_replay_parity_recorded",
    "daily_sector_shift_recorded",
    "daily_top_n_overlap_recorded",
    "adopted_shadow_output_stored",
    "legacy_candidate_output_stored",
    "operator_review_event_recorded",
    "rollback_trigger_evaluation_recorded",
    "secret_safe_export",
)

REQUIRED_APPROVAL_REQUIREMENTS = (
    "operator_approval_before_canary",
    "operator_rejection_triggers_rollback",
    "approval_event_fingerprint_recorded",
)


class CandidateScoringCanaryStatus(StrEnum):
    CANARY_PLAN_READY = "CANARY_PLAN_READY"
    DESIGN_ONLY = "DESIGN_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class CandidateScoringCanaryMode(StrEnum):
    READ_ONLY_CANARY = "READ_ONLY_CANARY"
    SHADOW_COMPARE_ONLY = "SHADOW_COMPARE_ONLY"
    LIMITED_RANKING_DRY_RUN = "LIMITED_RANKING_DRY_RUN"


class CanaryRollbackAction(StrEnum):
    ROLLBACK_TO_LEGACY = "ROLLBACK_TO_LEGACY"
    PAUSE_CANARY = "PAUSE_CANARY"
    REQUIRE_OPERATOR_REVIEW = "REQUIRE_OPERATOR_REVIEW"
    BLOCK_PROMOTION = "BLOCK_PROMOTION"


class CanaryRollbackSeverity(StrEnum):
    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


class CanaryRollbackOperator(StrEnum):
    LT = "<"
    GT = ">"
    EQ = "=="


class CandidateScoringCanaryPlanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str | None = Field(default=None, pattern=r"^CSCP-[0-9a-f]{24}$")
    source_aggregation_id: str = Field(pattern=r"^CSMR-[0-9a-f]{24}$")
    expected_p8p_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_adoption_id: str | None = Field(
        default=None, pattern=r"^FSA-[0-9a-f]{24}$"
    )
    canary_mode: CandidateScoringCanaryMode = (
        CandidateScoringCanaryMode.READ_ONLY_CANARY
    )
    canary_start_date: date
    canary_end_date: date
    min_canary_days: int = Field(default=20, ge=1)
    max_candidate_coverage_ratio: Decimal = Field(
        default=Decimal("0.1"), gt=0, le=1
    )
    max_top_n_drift_ratio: Decimal = Field(
        default=Decimal("0.25"), ge=0, le=1
    )
    max_rank_delta: Decimal = Field(default=Decimal("10"), ge=0)
    max_sector_shift_count: int = Field(default=2, ge=0)
    max_daily_churn_ratio: Decimal = Field(
        default=Decimal("0.25"), ge=0, le=1
    )
    min_top_n_overlap_ratio: Decimal = Field(
        default=Decimal("0.75"), ge=0, le=1
    )
    require_dual_run: bool = True
    require_operator_approval: bool = True
    require_daily_replay_audit: bool = True
    require_rollback_plan: bool = True
    require_final_safety_gate: bool = True
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_window(self) -> "CandidateScoringCanaryPlanConfig":
        if self.canary_end_date < self.canary_start_date:
            raise ValueError("canary_end_date must not precede canary_start_date")
        return self


class CanaryRollbackRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str = Field(pattern=r"^P8Q-RB-[A-Z0-9-]+$")
    metric: str = Field(min_length=1, max_length=80)
    operator: CanaryRollbackOperator
    threshold: Decimal | bool
    action: CanaryRollbackAction
    severity: CanaryRollbackSeverity
    enabled: Literal[True] = True


class CandidateScoringCanaryPlanEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    plan_id: str = Field(pattern=r"^CSCP-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_SCORING_CANARY_SCHEMA_VERSION
    status: CandidateScoringCanaryStatus
    source_aggregation_id: str = Field(pattern=r"^CSMR-[0-9a-f]{24}$")
    source_status: CandidateShadowMultidayStatus | None = None
    source_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    canary_mode: CandidateScoringCanaryMode
    canary_start_date: date
    canary_end_date: date
    min_canary_days: int = Field(ge=1)
    planned_dual_run_enabled: bool
    ranking_replacement_allowed: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    rollback_rules: list[CanaryRollbackRule]
    final_safety_gate_checks: list[str]
    audit_requirements: list[str]
    approval_requirements: list[str]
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
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "final_safety_gate_checks",
        "audit_requirements",
        "approval_requirements",
        "missing_inputs",
    )
    @classmethod
    def sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "CandidateScoringCanaryPlanEvidence":
        fingerprint = candidate_scoring_canary_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("candidate scoring canary fingerprint mismatch")
        if self.plan_id != "CSCP-" + fingerprint[:24]:
            raise ValueError("candidate scoring canary plan ID mismatch")
        return self


def candidate_scoring_canary_fingerprint(
    value: CandidateScoringCanaryPlanEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_SCORING_CANARY_SCHEMA_VERSION)
    for key in ("plan_id", "generated_at", "output_fingerprint"):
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
