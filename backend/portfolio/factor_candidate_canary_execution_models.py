"""P8R read-only multi-day candidate-scoring canary execution evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_canary_models import (
    CanaryRollbackAction,
    CanaryRollbackOperator,
    CanaryRollbackSeverity,
)


CANDIDATE_CANARY_EXECUTION_SCHEMA_VERSION = "p8r.v1"


class CandidateCanaryExecutionStatus(StrEnum):
    CANARY_OBSERVED = "CANARY_OBSERVED"
    CANARY_BREACH_DETECTED = "CANARY_BREACH_DETECTED"
    EXECUTION_BLOCKED = "EXECUTION_BLOCKED"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class CandidateScoringCanaryExecutionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str | None = Field(default=None, pattern=r"^CSCE-[0-9a-f]{24}$")
    source_plan_id: str = Field(pattern=r"^CSCP-[0-9a-f]{24}$")
    expected_plan_output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    expected_adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    start_date: date
    end_date: date
    min_observation_days: int = Field(default=20, ge=1)
    require_daily_replay_parity: bool = True
    require_dual_run: bool = True
    require_rollback_rule_evaluation: bool = True
    allow_breach: bool = False
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_window(self) -> "CandidateScoringCanaryExecutionConfig":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        return self


class CandidateScoringCanaryDailyInput(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    candidate_evidence_json: dict[str, Any] | None = None
    candidate_snapshot_json: dict[str, Any] | None = None
    sector_by_symbol: dict[str, str] | None = None
    market_regime: str | None = Field(default=None, max_length=80)
    expected_candidate_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def require_one_source(self) -> "CandidateScoringCanaryDailyInput":
        if (self.candidate_evidence_json is None) == (self.candidate_snapshot_json is None):
            raise ValueError("exactly one candidate daily source is required")
        return self


class RollbackRuleEvaluationResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    metric: str
    observed_value: Decimal | bool | None
    operator: CanaryRollbackOperator
    threshold: Decimal | bool
    passed: bool
    severity: CanaryRollbackSeverity
    action: CanaryRollbackAction
    reason_code: str


class CandidateScoringCanaryDailyObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    candidate_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    top_n_overlap_ratio: Decimal | None = Field(default=None, ge=0, le=1)
    top_n_drift_ratio: Decimal | None = Field(default=None, ge=0, le=1)
    mean_rank_delta: Decimal | None = Field(default=None, ge=0)
    max_rank_delta: Decimal | None = Field(default=None, ge=0)
    sector_shift_count: int | None = Field(default=None, ge=0)
    daily_churn_ratio: Decimal | None = Field(default=None, ge=0, le=1)
    replay_parity_passed: bool
    rollback_rule_results: list[RollbackRuleEvaluationResult]
    breach_detected: bool
    breach_reason_codes: list[str]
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

    @field_validator("breach_reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted(set(value))

    @model_validator(mode="after")
    def validate_breach(self) -> "CandidateScoringCanaryDailyObservation":
        if self.breach_detected != any(not item.passed for item in self.rollback_rule_results):
            raise ValueError("daily breach must match rollback results")
        return self


class AggregateRollbackRuleSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: str
    metric: str
    evaluation_count: int = Field(ge=0)
    breach_count: int = Field(ge=0)
    breach_day_ratio: Decimal = Field(ge=0, le=1)


class CandidateScoringCanaryExecutionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str = Field(pattern=r"^CSCE-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_CANARY_EXECUTION_SCHEMA_VERSION
    status: CandidateCanaryExecutionStatus
    source_plan_id: str = Field(pattern=r"^CSCP-[0-9a-f]{24}$")
    source_plan_output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    start_date: date
    end_date: date
    observation_day_count: int = Field(ge=0)
    breach_day_count: int = Field(ge=0)
    breach_day_ratio: Decimal = Field(ge=0, le=1)
    replay_parity_failure_count: int = Field(ge=0)
    mean_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    worst_top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    mean_rank_delta: Decimal = Field(ge=0)
    worst_rank_delta: Decimal = Field(ge=0)
    mean_churn_ratio: Decimal = Field(ge=0, le=1)
    worst_churn_ratio: Decimal = Field(ge=0, le=1)
    daily_observations: list[CandidateScoringCanaryDailyObservation]
    aggregate_rollback_rule_summary: list[AggregateRollbackRuleSummary]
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
    ranking_replacement_allowed: Literal[False] = False
    target_weight_replacement_allowed: Literal[False] = False
    order_intent_allowed: Literal[False] = False
    paper_order_allowed: Literal[False] = False
    oms_draft_allowed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes", "missing_inputs")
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
    def validate_evidence(self) -> "CandidateScoringCanaryExecutionEvidence":
        if self.observation_day_count != len(self.daily_observations):
            raise ValueError("observation day count mismatch")
        if self.breach_day_count != sum(item.breach_detected for item in self.daily_observations):
            raise ValueError("breach day count mismatch")
        fingerprint = candidate_canary_execution_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("candidate canary execution fingerprint mismatch")
        if self.execution_id != "CSCE-" + fingerprint[:24]:
            raise ValueError("candidate canary execution ID mismatch")
        return self


def candidate_canary_execution_fingerprint(
    value: CandidateScoringCanaryExecutionEvidence | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_CANARY_EXECUTION_SCHEMA_VERSION)
    for key in ("execution_id", "generated_at", "output_fingerprint"):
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
