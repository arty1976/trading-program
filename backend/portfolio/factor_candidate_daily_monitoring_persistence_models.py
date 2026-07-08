"""P8Y persistence, review, and rollback-candidate models for P8X monitoring.

P8Y persists the read-only ``DailyCaptureMonitoringSummary`` produced by P8X to
an append-only store with full replay parity. It records per trading-day entry
rows, an incident row for every day needing attention (breach / missing /
failed / shadow-inactive), and operator ACK / ESCALATE / DISMISS reviews. An
ESCALATE on a shadow-active, activation-bound breach/attention window produces a
``RankingRollbackReviewCandidate`` -- a proposal an operator can feed to the P8U
``REQUEST_ROLLBACK`` action. P8Y never runs that rollback and never replaces the
production P5C candidate ranking; every no-submit flag stays pinned false.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringStatus,
    DailyCaptureMonitoringSummary,
    DailyCaptureRunMode,
    TradingDayCaptureEntry,
    TradingDayCaptureStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
)


CANDIDATE_DAILY_MONITORING_PERSISTENCE_SCHEMA_VERSION = "p8y.v1"

# The P8U REQUEST_ROLLBACK action drives SHADOW_ACTIVE -> ROLLBACK_REQUESTED. A
# P8Y candidate only *proposes* this transition; it never applies it.
_ROLLBACK_ACTION = RankingActivationAction.REQUEST_ROLLBACK.value
_ROLLBACK_FROM_STATE = RankingRolloutActivationState.SHADOW_ACTIVE.value
_ROLLBACK_TO_STATE = RankingRolloutActivationState.ROLLBACK_REQUESTED.value

# Trading-day statuses that raise an operator incident row.
INCIDENT_STATUSES: tuple[TradingDayCaptureStatus, ...] = (
    TradingDayCaptureStatus.BREACH_FLAGGED,
    TradingDayCaptureStatus.MISSING,
    TradingDayCaptureStatus.FAILED,
    TradingDayCaptureStatus.SHADOW_INACTIVE,
)

# Monitoring statuses that make an escalation actionable as a rollback proposal.
_ROLLBACK_TRIGGER_STATUSES: frozenset[DailyCaptureMonitoringStatus] = frozenset(
    {
        DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED,
        DailyCaptureMonitoringStatus.MONITORING_ATTENTION,
    }
)


class DailyMonitoringReviewDecision(StrEnum):
    ACK = "ACK"
    ESCALATE = "ESCALATE"
    DISMISS = "DISMISS"


class DailyMonitoringPersistenceStatus(StrEnum):
    MONITORING_PLANNED = "MONITORING_PLANNED"
    MONITORING_CLEAR = "MONITORING_CLEAR"
    MONITORING_ATTENTION = "MONITORING_ATTENTION"
    MONITORING_BREACH = "MONITORING_BREACH"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    ROLLBACK_REVIEW_CANDIDATE = "ROLLBACK_REVIEW_CANDIDATE"
    DISMISSED = "DISMISSED"


class DailyMonitoringReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^DMRR-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_DAILY_MONITORING_PERSISTENCE_SCHEMA_VERSION
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: DailyMonitoringReviewDecision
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
    def validate_identifier(self) -> "DailyMonitoringReview":
        expected = "DMRR-" + daily_monitoring_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("daily monitoring review ID mismatch")
        return self


class RankingRollbackReviewCandidate(BaseModel):
    """Analysis-only proposal to run the P8U ``REQUEST_ROLLBACK`` action.

    The candidate binds to the P8U activation transition and adoption recorded in
    the P8X summary and to the ESCALATE review that raised it. It grants no
    authority: ``rollback_execution_allowed`` and every replacement flag stay
    pinned false, and ``executed`` is always false because P8Y never applies it.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(pattern=r"^DMRC-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_DAILY_MONITORING_PERSISTENCE_SCHEMA_VERSION
    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    adoption_id: str = Field(pattern=r"^FSA-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    escalation_review_id: str = Field(pattern=r"^DMRR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    trigger_monitoring_status: DailyCaptureMonitoringStatus
    breach_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    shadow_inactive_count: int = Field(ge=0)
    reason_codes: list[str] = Field(min_length=1)
    proposed_action: Literal["REQUEST_ROLLBACK"] = "REQUEST_ROLLBACK"
    from_state: Literal["SHADOW_ACTIVE"] = "SHADOW_ACTIVE"
    to_state: Literal["ROLLBACK_REQUESTED"] = "ROLLBACK_REQUESTED"
    rollback_execution_allowed: Literal[False] = False
    ranking_replacement_allowed: Literal[False] = False
    candidate_selection_replacement_allowed: Literal[False] = False
    executed: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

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
    def validate_candidate(self) -> "RankingRollbackReviewCandidate":
        if self.proposed_action != _ROLLBACK_ACTION:
            raise ValueError("proposed_action must be the P8U REQUEST_ROLLBACK action")
        if self.from_state != _ROLLBACK_FROM_STATE or self.to_state != _ROLLBACK_TO_STATE:
            raise ValueError("rollback candidate must bind the P8U transition states")
        if self.trigger_monitoring_status not in _ROLLBACK_TRIGGER_STATUSES:
            raise ValueError("rollback candidate trigger must be breach or attention")
        fingerprint = daily_monitoring_rollback_candidate_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("rollback candidate fingerprint mismatch")
        if self.candidate_id != "DMRC-" + fingerprint[:24]:
            raise ValueError("rollback candidate ID mismatch")
        return self


class DailyMonitoringPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    monitoring_status: str
    stored: bool
    idempotent: bool


class StoredDailyMonitoringSummary(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    summary: DailyCaptureMonitoringSummary
    reviews: list[DailyMonitoringReview] = Field(default_factory=list)
    rollback_candidates: list[RankingRollbackReviewCandidate] = Field(
        default_factory=list
    )
    evidence_status: DailyMonitoringPersistenceStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Column / fingerprint helpers
# ---------------------------------------------------------------------------

def daily_monitoring_summary_columns(
    summary: DailyCaptureMonitoringSummary,
) -> dict[str, Any]:
    return {
        "summary_id": summary.summary_id,
        "schema_version": summary.schema_version,
        "run_mode": summary.run_mode.value,
        "monitoring_status": summary.monitoring_status.value,
        "activation_transition_id": summary.activation_transition_id,
        "source_gate_id": summary.source_gate_id,
        "adoption_id": summary.adoption_id,
        "shadow_active": summary.shadow_active,
        "plan_start_date": summary.plan_start_date,
        "plan_end_date": summary.plan_end_date,
        "expected_day_count": summary.expected_day_count,
        "planned_count": summary.planned_count,
        "captured_count": summary.captured_count,
        "breach_count": summary.breach_count,
        "skipped_duplicate_count": summary.skipped_duplicate_count,
        "missing_count": summary.missing_count,
        "shadow_inactive_count": summary.shadow_inactive_count,
        "failed_count": summary.failed_count,
        "output_fingerprint": summary.output_fingerprint,
    }


def daily_monitoring_entry_columns(entry: TradingDayCaptureEntry) -> dict[str, Any]:
    return {
        "as_of_date": entry.as_of_date,
        "status": entry.status.value,
        "capture_id": entry.capture_id,
        "comparison_report_id": entry.comparison_report_id,
        "comparison_status": (
            entry.comparison_status.value if entry.comparison_status else None
        ),
        "legacy_capture_source": (
            entry.legacy_capture_source.value if entry.legacy_capture_source else None
        ),
        "reason_code": entry.reason_code,
        "detail": entry.detail,
        "entry_fingerprint": entry.entry_fingerprint,
    }


def incident_entries(
    summary: DailyCaptureMonitoringSummary,
) -> list[TradingDayCaptureEntry]:
    return [entry for entry in summary.entries if entry.status in INCIDENT_STATUSES]


def daily_monitoring_incident_fingerprint_payload(
    entry: TradingDayCaptureEntry,
) -> dict[str, Any]:
    return {
        "as_of_date": entry.as_of_date.isoformat(),
        "incident_type": entry.status.value,
        "reason_code": entry.reason_code,
        "detail": entry.detail,
        "capture_id": entry.capture_id,
        "comparison_report_id": entry.comparison_report_id,
        "entry_fingerprint": entry.entry_fingerprint,
    }


def daily_monitoring_incident_fingerprint(entry: TradingDayCaptureEntry) -> str:
    return paper_fingerprint(daily_monitoring_incident_fingerprint_payload(entry))


def daily_monitoring_incident_columns(entry: TradingDayCaptureEntry) -> dict[str, Any]:
    return {
        "as_of_date": entry.as_of_date,
        "incident_type": entry.status.value,
        "reason_code": entry.reason_code,
        "detail": entry.detail,
        "capture_id": entry.capture_id,
        "comparison_report_id": entry.comparison_report_id,
        "entry_fingerprint": entry.entry_fingerprint,
        "incident_fingerprint": daily_monitoring_incident_fingerprint(entry),
    }


def daily_monitoring_rollback_candidate_columns(
    candidate: RankingRollbackReviewCandidate,
) -> dict[str, Any]:
    return {
        "candidate_id": candidate.candidate_id,
        "summary_id": candidate.summary_id,
        "activation_transition_id": candidate.activation_transition_id,
        "adoption_id": candidate.adoption_id,
        "source_gate_id": candidate.source_gate_id,
        "escalation_review_id": candidate.escalation_review_id,
        "operator_name": candidate.operator_name,
        "trigger_monitoring_status": candidate.trigger_monitoring_status.value,
        "breach_count": candidate.breach_count,
        "missing_count": candidate.missing_count,
        "failed_count": candidate.failed_count,
        "shadow_inactive_count": candidate.shadow_inactive_count,
        "proposed_action": candidate.proposed_action,
        "from_state": candidate.from_state,
        "to_state": candidate.to_state,
        "reason_codes": list(candidate.reason_codes),
        "rollback_execution_allowed": candidate.rollback_execution_allowed,
        "ranking_replacement_allowed": candidate.ranking_replacement_allowed,
        "candidate_selection_replacement_allowed": (
            candidate.candidate_selection_replacement_allowed
        ),
        "executed": candidate.executed,
        "output_fingerprint": candidate.output_fingerprint,
    }


def daily_monitoring_storage_payload(
    summary: DailyCaptureMonitoringSummary,
) -> dict[str, Any]:
    return summary.model_dump(mode="json")


def daily_monitoring_from_storage_payload(
    payload: dict[str, Any],
) -> DailyCaptureMonitoringSummary:
    return DailyCaptureMonitoringSummary.model_validate(_jsonable(dict(payload)))


# The P8X monitoring summary pins 23 no-submit permission flags to false.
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
    "kis_path_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "rollback_execution_allowed",
)


def daily_monitoring_false_flags(
    summary: DailyCaptureMonitoringSummary,
) -> dict[str, bool]:
    return {key: getattr(summary, key) for key in _FALSE_FLAG_KEYS}


def daily_monitoring_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", CANDIDATE_DAILY_MONITORING_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def daily_monitoring_rollback_candidate_fingerprint(
    value: BaseModel | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", CANDIDATE_DAILY_MONITORING_PERSISTENCE_SCHEMA_VERSION
    )
    for key in ("candidate_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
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
