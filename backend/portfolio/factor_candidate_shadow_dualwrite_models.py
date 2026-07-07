"""P8V shadow dual-write ranking output / daily comparison evidence models.

P8V runs only while the P8U activation journal is in ``SHADOW_ACTIVE`` (output
mode ``DUAL_WRITE_SHADOW``). It persists the legacy ranking output and the
adopted shadow ranking output side by side, then produces a daily comparison
report with top-N overlap/drift, rank delta, day-over-day churn, and sector
shift metrics, flagging breach candidates.

Everything here is observation evidence: the legacy ranking stays authoritative
in every record and report, ``candidate_selection_replacement_allowed`` and all
no-submit flags are pinned false, and a ``SHADOW_BREACH_CANDIDATE`` report only
recommends an operator review (e.g. P8U ``REQUEST_ROLLBACK``) — it never
executes anything.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint


CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION = "p8v.v1"


class RankingOutputSide(StrEnum):
    LEGACY = "LEGACY"
    ADOPTED_SHADOW = "ADOPTED_SHADOW"


class ShadowDailyComparisonStatus(StrEnum):
    SHADOW_COMPARED = "SHADOW_COMPARED"
    SHADOW_BREACH_CANDIDATE = "SHADOW_BREACH_CANDIDATE"


class RankingOutputEntry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(min_length=1, max_length=20)
    rank: int = Field(ge=1)
    score: Decimal
    sector: str = Field(min_length=1, max_length=60)

    @field_validator("symbol", "sector")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("entry text fields must not be blank")
        return value


class ShadowRankingOutputRecord(BaseModel):
    """One side (legacy or adopted-shadow) of the dual-write for one day."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
    side: RankingOutputSide
    as_of_date: date
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    entries: list[RankingOutputEntry] = Field(min_length=1)
    entry_count: int = Field(ge=1)
    ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(min_length=1)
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

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_record(self) -> "ShadowRankingOutputRecord":
        ranks = [entry.rank for entry in self.entries]
        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError("entries must be sorted by contiguous rank 1..N")
        symbols = {entry.symbol for entry in self.entries}
        if len(symbols) != len(self.entries):
            raise ValueError("entry symbols must be unique")
        if self.entry_count != len(self.entries):
            raise ValueError("entry_count mismatch")
        if shadow_ranking_entries_fingerprint(self.entries) != self.ranking_fingerprint:
            raise ValueError("shadow ranking entries fingerprint mismatch")
        fingerprint = shadow_ranking_output_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("shadow ranking output fingerprint mismatch")
        if self.record_id != "CSRO-" + fingerprint[:24]:
            raise ValueError("shadow ranking output record ID mismatch")
        return self


class ShadowComparisonPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    top_n: int = Field(default=10, ge=1)
    min_top_n_overlap_ratio: Decimal = Field(default=Decimal("0.75"), ge=0, le=1)
    max_rank_delta: Decimal = Field(default=Decimal("10"), ge=0)
    max_churn_ratio: Decimal = Field(default=Decimal("0.25"), ge=0, le=1)
    max_sector_shift_count: int = Field(default=3, ge=0)


class ShadowDailyComparisonReport(BaseModel):
    """Daily legacy-vs-adopted comparison over one dual-write pair."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str = Field(pattern=r"^CSDR-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION
    status: ShadowDailyComparisonStatus
    as_of_date: date
    activation_transition_id: str = Field(pattern=r"^CRAT-[0-9a-f]{24}$")
    source_gate_id: str | None = Field(default=None, pattern=r"^CRRG-[0-9a-f]{24}$")
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    legacy_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    adopted_record_id: str = Field(pattern=r"^CSRO-[0-9a-f]{24}$")
    previous_adopted_record_id: str | None = Field(
        default=None, pattern=r"^CSRO-[0-9a-f]{24}$"
    )
    legacy_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_ranking_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: ShadowComparisonPolicy
    top_n_overlap_ratio: Decimal = Field(ge=0, le=1)
    top_n_drift_ratio: Decimal = Field(ge=0, le=1)
    mean_rank_delta: Decimal = Field(ge=0)
    max_rank_delta: Decimal = Field(ge=0)
    churn_ratio: Decimal | None = Field(default=None, ge=0, le=1)
    sector_shift_count: int = Field(ge=0)
    common_symbol_count: int = Field(ge=0)
    legacy_only_count: int = Field(ge=0)
    adopted_only_count: int = Field(ge=0)
    breach_reason_codes: list[str]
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

    @field_validator("reason_codes", "breach_reason_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("reason_codes")
    @classmethod
    def require_reasons(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("reason_codes must not be empty")
        return value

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
    def validate_report(self) -> "ShadowDailyComparisonReport":
        if self.legacy_record_id == self.adopted_record_id:
            raise ValueError("legacy and adopted records must differ")
        if self.top_n_drift_ratio != Decimal("1") - self.top_n_overlap_ratio:
            raise ValueError("top_n_drift_ratio must equal 1 - top_n_overlap_ratio")
        breach_expected = bool(self.breach_reason_codes)
        breach_actual = (
            self.status is ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE
        )
        if breach_expected != breach_actual:
            raise ValueError("status must reflect breach_reason_codes")
        fingerprint = shadow_daily_comparison_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("shadow daily comparison fingerprint mismatch")
        if self.report_id != "CSDR-" + fingerprint[:24]:
            raise ValueError("shadow daily comparison report ID mismatch")
        return self


def shadow_ranking_entries_fingerprint(
    entries: list[RankingOutputEntry] | list[dict[str, Any]],
) -> str:
    return paper_fingerprint(_jsonable(list(entries)))


def shadow_ranking_output_fingerprint(
    value: ShadowRankingOutputRecord | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION)
    for key in ("record_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def shadow_daily_comparison_fingerprint(
    value: ShadowDailyComparisonReport | dict[str, Any],
) -> str:
    payload = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload.setdefault("schema_version", CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION)
    for key in ("report_id", "generated_at", "output_fingerprint"):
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
