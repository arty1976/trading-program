"""P8S persistence, review, and stored-evidence models for P8R canary execution.

P8S persists the read-only ``CandidateScoringCanaryExecutionEvidence`` produced
by P8R to an append-only store with full replay parity. It records daily
observation rows, aggregate rollback-rule rows, and a denormalised breach
summary, and it captures operator APPROVED / REJECTED reviews. A
``CANARY_REVIEW_CANDIDATE`` status is analysis-only: it grants no order
permission and never replaces the production P5C candidate ranking. Ranking
application stays blocked in every state.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_canary_execution_models import (
    AggregateRollbackRuleSummary,
    CandidateScoringCanaryDailyObservation,
    CandidateScoringCanaryExecutionEvidence,
)


KIS_CANDIDATE_CANARY_EXECUTION_PERSISTENCE_SCHEMA_VERSION = "p8s.v1"


class CandidateCanaryExecutionReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class CandidateCanaryExecutionPersistenceStatus(StrEnum):
    CANARY_REVIEW_CANDIDATE = "CANARY_REVIEW_CANDIDATE"
    CANARY_BLOCKED = "CANARY_BLOCKED"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class CandidateCanaryExecutionReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^CCRR-[0-9a-f]{24}$")
    schema_version: str = KIS_CANDIDATE_CANARY_EXECUTION_PERSISTENCE_SCHEMA_VERSION
    execution_id: str = Field(pattern=r"^CSCE-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: CandidateCanaryExecutionReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "CandidateCanaryExecutionReview":
        expected = "CCRR-" + candidate_canary_execution_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("candidate canary execution review ID mismatch")
        return self


class CandidateCanaryExecutionPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_id: str = Field(pattern=r"^CSCE-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


class StoredCandidateCanaryExecution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: CandidateScoringCanaryExecutionEvidence
    reviews: list[CandidateCanaryExecutionReview] = Field(default_factory=list)
    evidence_status: CandidateCanaryExecutionPersistenceStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Column / fingerprint helpers
# ---------------------------------------------------------------------------

def _text(value: Any) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def _opt_text(value: Any) -> str | None:
    return None if value is None else _text(value)


def canary_execution_columns(
    evidence: CandidateScoringCanaryExecutionEvidence,
) -> dict[str, Any]:
    return {
        "execution_id": evidence.execution_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "source_plan_id": evidence.source_plan_id,
        "source_plan_output_fingerprint": evidence.source_plan_output_fingerprint,
        "adoption_id": evidence.adoption_id,
        "policy_fingerprint": evidence.policy_fingerprint,
        "start_date": evidence.start_date,
        "end_date": evidence.end_date,
        "observation_day_count": evidence.observation_day_count,
        "breach_day_count": evidence.breach_day_count,
        "breach_day_ratio": _text(evidence.breach_day_ratio),
        "replay_parity_failure_count": evidence.replay_parity_failure_count,
        "mean_top_n_overlap_ratio": _text(evidence.mean_top_n_overlap_ratio),
        "worst_top_n_overlap_ratio": _text(evidence.worst_top_n_overlap_ratio),
        "mean_rank_delta": _text(evidence.mean_rank_delta),
        "worst_rank_delta": _text(evidence.worst_rank_delta),
        "mean_churn_ratio": _text(evidence.mean_churn_ratio),
        "worst_churn_ratio": _text(evidence.worst_churn_ratio),
        "output_fingerprint": evidence.output_fingerprint,
    }


def canary_execution_day_fingerprint_payload(
    observation: CandidateScoringCanaryDailyObservation,
) -> dict[str, Any]:
    return {
        "as_of_date": observation.as_of_date.isoformat(),
        "candidate_fingerprint": observation.candidate_fingerprint,
        "legacy_output_fingerprint": observation.legacy_output_fingerprint,
        "adopted_output_fingerprint": observation.adopted_output_fingerprint,
        "top_n_overlap_ratio": _opt_text(observation.top_n_overlap_ratio),
        "top_n_drift_ratio": _opt_text(observation.top_n_drift_ratio),
        "mean_rank_delta": _opt_text(observation.mean_rank_delta),
        "max_rank_delta": _opt_text(observation.max_rank_delta),
        "sector_shift_count": observation.sector_shift_count,
        "daily_churn_ratio": _opt_text(observation.daily_churn_ratio),
        "replay_parity_passed": observation.replay_parity_passed,
        "breach_detected": observation.breach_detected,
        "breach_reason_codes": list(observation.breach_reason_codes),
    }


def canary_execution_day_fingerprint(
    observation: CandidateScoringCanaryDailyObservation,
) -> str:
    return paper_fingerprint(canary_execution_day_fingerprint_payload(observation))


def canary_execution_day_columns(
    observation: CandidateScoringCanaryDailyObservation,
) -> dict[str, Any]:
    return {
        "as_of_date": observation.as_of_date,
        "candidate_fingerprint": observation.candidate_fingerprint,
        "legacy_output_fingerprint": observation.legacy_output_fingerprint,
        "adopted_output_fingerprint": observation.adopted_output_fingerprint,
        "top_n_overlap_ratio": _opt_text(observation.top_n_overlap_ratio),
        "top_n_drift_ratio": _opt_text(observation.top_n_drift_ratio),
        "mean_rank_delta": _opt_text(observation.mean_rank_delta),
        "max_rank_delta": _opt_text(observation.max_rank_delta),
        "sector_shift_count": observation.sector_shift_count,
        "daily_churn_ratio": _opt_text(observation.daily_churn_ratio),
        "replay_parity_passed": observation.replay_parity_passed,
        "breach_detected": observation.breach_detected,
        "breach_reason_codes": list(observation.breach_reason_codes),
        "rollback_rule_results": [
            _jsonable(result.model_dump(mode="python"))
            for result in observation.rollback_rule_results
        ],
        "observation_fingerprint": canary_execution_day_fingerprint(observation),
    }


def canary_execution_rule_columns(
    summary: AggregateRollbackRuleSummary,
) -> dict[str, Any]:
    return {
        "rule_id": summary.rule_id,
        "metric": summary.metric,
        "evaluation_count": summary.evaluation_count,
        "breach_count": summary.breach_count,
        "breach_day_ratio": _text(summary.breach_day_ratio),
    }


def canary_execution_storage_payload(
    evidence: CandidateScoringCanaryExecutionEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def canary_execution_from_storage_payload(
    payload: dict[str, Any],
) -> CandidateScoringCanaryExecutionEvidence:
    return CandidateScoringCanaryExecutionEvidence.model_validate(_jsonable(dict(payload)))


# P8R execution evidence pins 18 no-submit permission flags to false.
_FALSE_FLAG_KEYS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "ranking_replacement_allowed",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
)


def canary_execution_false_flags(
    evidence: CandidateScoringCanaryExecutionEvidence,
) -> dict[str, bool]:
    return {key: getattr(evidence, key) for key in _FALSE_FLAG_KEYS}


def candidate_canary_execution_review_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", KIS_CANDIDATE_CANARY_EXECUTION_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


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
