"""P8N shadow-only validation models for P5C candidate evidence."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.data.factor_models import CandidateFactorEvidence
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
    FactorInputRow,
)


FACTOR_CANDIDATE_SHADOW_SCHEMA_VERSION = "p8n.v1"


class MinCrossSectionStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class CandidateShadowMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    sector: str | None = None
    legacy_score: Decimal
    adopted_score: Decimal | None = None
    score_delta: Decimal | None = None
    legacy_rank: int = Field(ge=1)
    adopted_rank: int | None = Field(default=None, ge=1)
    rank_delta: int | None = None
    missing_factor_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_shadow_values(self) -> "CandidateShadowMetric":
        adopted_values = (self.adopted_score, self.score_delta, self.adopted_rank, self.rank_delta)
        if any(value is not None for value in adopted_values) and any(
            value is None for value in adopted_values
        ):
            raise ValueError("adopted shadow metric fields must be all present or all absent")
        if self.adopted_score is not None:
            if self.score_delta != self.adopted_score - self.legacy_score:
                raise ValueError("shadow score delta mismatch")
            if self.rank_delta != self.adopted_rank - self.legacy_rank:
                raise ValueError("shadow rank delta mismatch")
        return self


class CandidateAdapterResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rows: list[FactorInputRow]
    legacy_scores: dict[str, Decimal]
    missing_factor_count_by_symbol: dict[str, int]
    sectors: dict[str, str | None]
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class FactorCandidateShadowEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    validation_id: str = Field(min_length=1, max_length=120)
    schema_version: str = FACTOR_CANDIDATE_SHADOW_SCHEMA_VERSION
    status: FactorEngineValidationStatus
    adoption_id: str | None = Field(default=None, pattern=r"^FSA-[0-9a-f]{24}$")
    policy_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    as_of_date: date
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    legacy_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    adopted_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    candidate_count: int = Field(ge=0)
    top_n: int = Field(ge=1)
    changed_symbol_count: int | None = Field(default=None, ge=0)
    top_n_overlap: int | None = Field(default=None, ge=0)
    missing_factor_count: int = Field(ge=0)
    min_cross_section_status: MinCrossSectionStatus
    sector_distribution_shift: dict[str, int] | None = None
    symbol_metrics: list[CandidateShadowMetric]
    legacy_candidates_preserved: Literal[True] = True
    reason_codes: list[str] = Field(min_length=1)
    next_step_recommendation: str = "P8N_SHADOW_REVIEW_ONLY"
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

    @field_validator("reason_codes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "FactorCandidateShadowEvidence":
        if self.candidate_count != len(self.symbol_metrics):
            raise ValueError("candidate_count must match symbol metrics")
        if self.status is FactorEngineValidationStatus.SHADOW_VALIDATED:
            if not self.adoption_id or not self.adopted_output_fingerprint:
                raise ValueError("SHADOW_VALIDATED requires adopted policy outputs")
            if any(item.adopted_score is None for item in self.symbol_metrics):
                raise ValueError("SHADOW_VALIDATED requires adopted symbol metrics")
        if factor_candidate_shadow_fingerprint(self) != self.output_fingerprint:
            raise ValueError("factor candidate shadow evidence fingerprint mismatch")
        return self


class FactorCandidateShadowResult(BaseModel):
    """Original P5C candidates plus analysis-only shadow evidence."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidates: list[CandidateFactorEvidence]
    evidence: FactorCandidateShadowEvidence


def candidate_shadow_input_fingerprint(
    candidates: list[CandidateFactorEvidence],
    *,
    as_of_date: date,
    sectors: dict[str, str | None],
) -> str:
    payload = {
        "as_of_date": as_of_date.isoformat(),
        "candidates": [
            item.model_dump(mode="json")
            for item in sorted(candidates, key=lambda candidate: candidate.symbol)
        ],
        "sectors": dict(sorted(sectors.items())),
    }
    return paper_fingerprint(payload)


def factor_candidate_shadow_fingerprint(
    evidence: FactorCandidateShadowEvidence | dict[str, Any],
) -> str:
    payload = (
        evidence.model_dump(mode="python")
        if isinstance(evidence, BaseModel)
        else dict(evidence)
    )
    payload.setdefault("schema_version", FACTOR_CANDIDATE_SHADOW_SCHEMA_VERSION)
    for key in ("generated_at", "output_fingerprint"):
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
