"""P8X daily P5C dual-write capture orchestration / monitoring evidence models.

P8X plans and runs the P8W capture bridge across a set of trading days, then
produces an operator daily monitoring summary. For each expected trading day it
classifies the outcome — planned, captured, breach-flagged, duplicate-skipped,
missing input, shadow-inactive, or failed — and aggregates counts across the
window.

P8X is pure orchestration: it drives P8W (which drives P8V) but never gains any
new authority. The production P5C candidate selection is never replaced, the
adopted ranking is never authoritative, and every no-submit flag stays pinned
false with ``network_calls`` == 0.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    LegacyCaptureSource,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowDailyComparisonStatus,
)


CANDIDATE_DAILY_CAPTURE_SCHEMA_VERSION = "p8x.v1"


class DailyCaptureRunMode(StrEnum):
    PLAN = "PLAN"
    EXECUTE = "EXECUTE"


class TradingDayCaptureStatus(StrEnum):
    PLANNED = "PLANNED"
    CAPTURED = "CAPTURED"
    BREACH_FLAGGED = "BREACH_FLAGGED"
    SKIPPED_DUPLICATE = "SKIPPED_DUPLICATE"
    MISSING = "MISSING"
    SHADOW_INACTIVE = "SHADOW_INACTIVE"
    FAILED = "FAILED"


class DailyCaptureMonitoringStatus(StrEnum):
    MONITORING_PLANNED = "MONITORING_PLANNED"
    MONITORING_OK = "MONITORING_OK"
    MONITORING_BREACH_FLAGGED = "MONITORING_BREACH_FLAGGED"
    MONITORING_ATTENTION = "MONITORING_ATTENTION"


# Statuses that require operator attention in an EXECUTE run.
_ATTENTION_STATUSES = frozenset(
    {
        TradingDayCaptureStatus.MISSING,
        TradingDayCaptureStatus.SHADOW_INACTIVE,
        TradingDayCaptureStatus.FAILED,
    }
)


class TradingDayCaptureEntry(BaseModel):
    """One trading day's planned or executed capture outcome."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date
    status: TradingDayCaptureStatus
    capture_id: str | None = Field(default=None, pattern=r"^CDWC-[0-9a-f]{24}$")
    comparison_report_id: str | None = Field(
        default=None, pattern=r"^CSDR-[0-9a-f]{24}$"
    )
    comparison_status: ShadowDailyComparisonStatus | None = None
    legacy_capture_source: LegacyCaptureSource | None = None
    reason_code: str = Field(min_length=1, max_length=120)
    detail: str | None = Field(default=None, max_length=300)
    entry_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_code")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("reason_code must not be blank")
        return value

    @model_validator(mode="after")
    def validate_entry(self) -> "TradingDayCaptureEntry":
        if ranking_daily_capture_entry_fingerprint(self) != self.entry_fingerprint:
            raise ValueError("daily capture entry fingerprint mismatch")
        return self


class DailyCaptureMonitoringSummary(BaseModel):
    """Operator daily monitoring summary over a window of trading days."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    summary_id: str = Field(pattern=r"^CDMS-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_DAILY_CAPTURE_SCHEMA_VERSION
    run_mode: DailyCaptureRunMode
    monitoring_status: DailyCaptureMonitoringStatus
    activation_transition_id: str | None = Field(
        default=None, pattern=r"^CRAT-[0-9a-f]{24}$"
    )
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    shadow_active: bool
    plan_start_date: date
    plan_end_date: date
    expected_day_count: int = Field(ge=1)
    planned_count: int = Field(ge=0)
    captured_count: int = Field(ge=0)
    breach_count: int = Field(ge=0)
    skipped_duplicate_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    shadow_inactive_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    entries: list[TradingDayCaptureEntry] = Field(min_length=1)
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
    kis_path_allowed: Literal[False] = False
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

    @field_validator("entries")
    @classmethod
    def sort_entries(
        cls, value: list[TradingDayCaptureEntry]
    ) -> list[TradingDayCaptureEntry]:
        ordered = sorted(value, key=lambda item: item.as_of_date)
        dates = [item.as_of_date for item in ordered]
        if len(set(dates)) != len(dates):
            raise ValueError("entries must have unique trading days")
        return ordered

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_summary(self) -> "DailyCaptureMonitoringSummary":
        if self.plan_end_date < self.plan_start_date:
            raise ValueError("plan_end_date must not precede plan_start_date")
        if len(self.entries) != self.expected_day_count:
            raise ValueError("entry count must equal expected_day_count")
        if not all(
            self.plan_start_date <= entry.as_of_date <= self.plan_end_date
            for entry in self.entries
        ):
            raise ValueError("entries must fall within the plan window")
        counts = _status_counts(self.entries)
        expected = {
            "planned_count": counts[TradingDayCaptureStatus.PLANNED],
            "captured_count": counts[TradingDayCaptureStatus.CAPTURED],
            "breach_count": counts[TradingDayCaptureStatus.BREACH_FLAGGED],
            "skipped_duplicate_count": counts[TradingDayCaptureStatus.SKIPPED_DUPLICATE],
            "missing_count": counts[TradingDayCaptureStatus.MISSING],
            "shadow_inactive_count": counts[TradingDayCaptureStatus.SHADOW_INACTIVE],
            "failed_count": counts[TradingDayCaptureStatus.FAILED],
        }
        for field_name, value in expected.items():
            if getattr(self, field_name) != value:
                raise ValueError(f"{field_name} does not match entry statuses")
        if self.monitoring_status is not _monitoring_status(self.run_mode, self.entries):
            raise ValueError("monitoring_status does not match entry statuses")
        fingerprint = daily_capture_monitoring_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("daily capture monitoring fingerprint mismatch")
        if self.summary_id != "CDMS-" + fingerprint[:24]:
            raise ValueError("daily capture monitoring summary ID mismatch")
        return self


def _status_counts(
    entries: list[TradingDayCaptureEntry],
) -> dict[TradingDayCaptureStatus, int]:
    counts = {status: 0 for status in TradingDayCaptureStatus}
    for entry in entries:
        counts[entry.status] += 1
    return counts


def _monitoring_status(
    run_mode: DailyCaptureRunMode, entries: list[TradingDayCaptureEntry]
) -> DailyCaptureMonitoringStatus:
    if run_mode is DailyCaptureRunMode.PLAN:
        return DailyCaptureMonitoringStatus.MONITORING_PLANNED
    statuses = {entry.status for entry in entries}
    if statuses & _ATTENTION_STATUSES:
        return DailyCaptureMonitoringStatus.MONITORING_ATTENTION
    if TradingDayCaptureStatus.BREACH_FLAGGED in statuses:
        return DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED
    return DailyCaptureMonitoringStatus.MONITORING_OK


def compute_monitoring_status(
    run_mode: DailyCaptureRunMode, entries: list[TradingDayCaptureEntry]
) -> DailyCaptureMonitoringStatus:
    return _monitoring_status(run_mode, entries)


def ranking_daily_capture_entry_fingerprint(
    value: TradingDayCaptureEntry | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.pop("entry_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def daily_capture_monitoring_fingerprint(
    value: DailyCaptureMonitoringSummary | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_DAILY_CAPTURE_SCHEMA_VERSION)
    for key in ("summary_id", "generated_at", "output_fingerprint"):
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
