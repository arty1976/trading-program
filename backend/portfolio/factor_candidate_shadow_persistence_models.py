"""P8O typed persistence, review, and rollout-policy models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_shadow_models import (
    CandidateShadowMetric,
    FactorCandidateShadowEvidence,
)


CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION = "p8o.v1"


class CandidateShadowReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class CandidateShadowRolloutStatus(StrEnum):
    ROLLOUT_REVIEW_CANDIDATE = "ROLLOUT_REVIEW_CANDIDATE"
    ROLLOUT_BLOCKED = "ROLLOUT_BLOCKED"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class CandidateMovement(StrEnum):
    PROMOTED = "PROMOTED"
    DEMOTED = "DEMOTED"
    UNCHANGED = "UNCHANGED"
    NEW_TOP_N = "NEW_TOP_N"
    DROPPED_FROM_TOP_N = "DROPPED_FROM_TOP_N"
    UNKNOWN = "UNKNOWN"


class CandidateShadowRolloutPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_allowed_top_n_drift_ratio: Decimal = Field(
        default=Decimal("0.50"), ge=0, le=1
    )
    max_allowed_mean_rank_delta: Decimal = Field(default=Decimal("3"), ge=0)
    max_allowed_max_rank_delta: int = Field(default=10, ge=0)
    max_allowed_sector_shift_count: int = Field(default=2, ge=0)
    min_top_n_overlap_ratio: Decimal = Field(default=Decimal("0.50"), ge=0, le=1)
    allow_sector_shift_without_sector_data: bool = False
    require_operator_review: bool = True


class CandidateShadowReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^CSRR-[0-9a-f]{24}$")
    schema_version: str = CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION
    shadow_validation_id: str = Field(min_length=1, max_length=120)
    operator_name: str = Field(min_length=1, max_length=120)
    decision: CandidateShadowReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("operator_name and reason are required")
        return normalized

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "CandidateShadowReview":
        if self.review_id != "CSRR-" + candidate_shadow_review_fingerprint(self)[:24]:
            raise ValueError("candidate shadow review ID mismatch")
        return self


class CandidateShadowStoredRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    sector: str | None = None
    legacy_score: Decimal
    adopted_score: Decimal | None = None
    score_delta: Decimal | None = None
    legacy_rank: int = Field(ge=1)
    adopted_rank: int | None = Field(default=None, ge=1)
    rank_delta: int | None = None
    legacy_in_top_n: bool
    adopted_in_top_n: bool
    movement: CandidateMovement
    row_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_row(self) -> "CandidateShadowStoredRow":
        if self.adopted_score is not None and self.score_delta != self.adopted_score - self.legacy_score:
            raise ValueError("candidate shadow score delta mismatch")
        if self.adopted_rank is not None and self.rank_delta != self.adopted_rank - self.legacy_rank:
            raise ValueError("candidate shadow rank delta mismatch")
        if candidate_shadow_row_fingerprint(self) != self.row_fingerprint:
            raise ValueError("candidate shadow row fingerprint mismatch")
        return self


class CandidateShadowSectorShift(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sector: str = Field(min_length=1, max_length=80)
    legacy_top_n_count: int = Field(ge=0)
    adopted_top_n_count: int = Field(ge=0)
    count_delta: int
    shift_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_shift(self) -> "CandidateShadowSectorShift":
        if self.count_delta != self.adopted_top_n_count - self.legacy_top_n_count:
            raise ValueError("candidate shadow sector count delta mismatch")
        if candidate_shadow_sector_fingerprint(self) != self.shift_fingerprint:
            raise ValueError("candidate shadow sector fingerprint mismatch")
        return self


class CandidateShadowPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    shadow_validation_id: str
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


class StoredCandidateShadowValidation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: FactorCandidateShadowEvidence
    rows: list[CandidateShadowStoredRow]
    sector_shifts: list[CandidateShadowSectorShift]
    reviews: list[CandidateShadowReview] = Field(default_factory=list)
    rollout_policy: CandidateShadowRolloutPolicy
    rollout_status: CandidateShadowRolloutStatus
    rollout_reason_codes: list[str]
    persisted_at: datetime
    candidate_ranking_apply_allowed: Literal[False] = False
    target_weight_generation_allowed: Literal[False] = False
    order_intent_generation_allowed: Literal[False] = False


def candidate_shadow_rows(
    evidence: FactorCandidateShadowEvidence,
) -> list[CandidateShadowStoredRow]:
    rows: list[CandidateShadowStoredRow] = []
    for metric in evidence.symbol_metrics:
        legacy_top = metric.legacy_rank <= evidence.top_n
        adopted_top = (
            metric.adopted_rank is not None and metric.adopted_rank <= evidence.top_n
        )
        movement = _movement(metric, legacy_top=legacy_top, adopted_top=adopted_top)
        payload = {
            "symbol": metric.symbol,
            "sector": metric.sector,
            "legacy_score": metric.legacy_score,
            "adopted_score": metric.adopted_score,
            "score_delta": metric.score_delta,
            "legacy_rank": metric.legacy_rank,
            "adopted_rank": metric.adopted_rank,
            "rank_delta": metric.rank_delta,
            "legacy_in_top_n": legacy_top,
            "adopted_in_top_n": adopted_top,
            "movement": movement.value,
        }
        rows.append(
            CandidateShadowStoredRow(
                row_fingerprint=candidate_shadow_row_fingerprint(payload),
                **payload,
            )
        )
    return sorted(rows, key=lambda item: item.symbol)


def candidate_shadow_sector_shifts(
    evidence: FactorCandidateShadowEvidence,
) -> list[CandidateShadowSectorShift]:
    if evidence.sector_distribution_shift is None:
        return []
    rows = candidate_shadow_rows(evidence)
    sectors = sorted({row.sector for row in rows if row.sector is not None})
    shifts: list[CandidateShadowSectorShift] = []
    for sector in sectors:
        legacy_count = sum(
            row.sector == sector and row.legacy_in_top_n for row in rows
        )
        adopted_count = sum(
            row.sector == sector and row.adopted_in_top_n for row in rows
        )
        payload = {
            "sector": sector,
            "legacy_top_n_count": legacy_count,
            "adopted_top_n_count": adopted_count,
            "count_delta": adopted_count - legacy_count,
        }
        shifts.append(
            CandidateShadowSectorShift(
                shift_fingerprint=candidate_shadow_sector_fingerprint(payload),
                **payload,
            )
        )
    return shifts


def candidate_shadow_summary_columns(
    evidence: FactorCandidateShadowEvidence,
) -> dict[str, Any]:
    rows = candidate_shadow_rows(evidence)
    shifts = candidate_shadow_sector_shifts(evidence)
    score_deltas = [abs(row.score_delta) for row in rows if row.score_delta is not None]
    rank_deltas = [abs(row.rank_delta) for row in rows if row.rank_delta is not None]
    overlap_ratio = (
        None
        if evidence.top_n_overlap is None
        else Decimal(evidence.top_n_overlap) / Decimal(evidence.top_n)
    )
    return {
        "shadow_validation_id": evidence.validation_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "adoption_id": evidence.adoption_id,
        "policy_fingerprint": evidence.policy_fingerprint,
        "candidate_evidence_id": None,
        "as_of_date": evidence.as_of_date,
        "candidate_count": len(rows),
        "changed_symbol_count": sum(
            row.rank_delta not in (None, 0) for row in rows
        ) if evidence.changed_symbol_count is not None else None,
        "top_n": evidence.top_n,
        "top_n_overlap_count": sum(
            row.legacy_in_top_n and row.adopted_in_top_n for row in rows
        ) if evidence.top_n_overlap is not None else None,
        "top_n_overlap_ratio": _text_or_none(overlap_ratio),
        "max_abs_score_delta": _text_or_none(max(score_deltas) if score_deltas else None),
        "max_abs_rank_delta": max(rank_deltas) if rank_deltas else None,
        "mean_abs_score_delta": _text_or_none(_mean(score_deltas)),
        "mean_abs_rank_delta": _text_or_none(_mean(rank_deltas)),
        "sector_shift_count": (
            sum(shift.count_delta != 0 for shift in shifts)
            if evidence.sector_distribution_shift is not None
            else None
        ),
        "input_fingerprint": evidence.input_fingerprint,
        "legacy_output_fingerprint": evidence.legacy_output_fingerprint,
        "adopted_output_fingerprint": evidence.adopted_output_fingerprint,
        "output_fingerprint": evidence.output_fingerprint,
    }


def candidate_shadow_storage_payload(
    evidence: FactorCandidateShadowEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def candidate_shadow_row_columns(row: CandidateShadowStoredRow) -> dict[str, Any]:
    return {
        "symbol": row.symbol,
        "sector": row.sector,
        "legacy_score": _text_or_none(row.legacy_score),
        "adopted_score": _text_or_none(row.adopted_score),
        "score_delta": _text_or_none(row.score_delta),
        "legacy_rank": row.legacy_rank,
        "adopted_rank": row.adopted_rank,
        "rank_delta": row.rank_delta,
        "legacy_in_top_n": row.legacy_in_top_n,
        "adopted_in_top_n": row.adopted_in_top_n,
        "movement": row.movement.value,
        "row_fingerprint": row.row_fingerprint,
    }


def candidate_shadow_sector_columns(
    shift: CandidateShadowSectorShift,
) -> dict[str, Any]:
    return {
        "sector": shift.sector,
        "legacy_top_n_count": shift.legacy_top_n_count,
        "adopted_top_n_count": shift.adopted_top_n_count,
        "count_delta": shift.count_delta,
        "shift_fingerprint": shift.shift_fingerprint,
    }


def candidate_shadow_from_storage_payload(
    payload: dict[str, Any],
) -> FactorCandidateShadowEvidence:
    return FactorCandidateShadowEvidence.model_validate(payload)


def candidate_shadow_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        _jsonable(value.model_dump(mode="python"))
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def candidate_shadow_row_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        _jsonable(value.model_dump(mode="python"))
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.pop("row_fingerprint", None)
    return paper_fingerprint(payload)


def candidate_shadow_sector_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        _jsonable(value.model_dump(mode="python"))
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.pop("shift_fingerprint", None)
    return paper_fingerprint(payload)


def _movement(
    metric: CandidateShadowMetric, *, legacy_top: bool, adopted_top: bool
) -> CandidateMovement:
    if metric.adopted_rank is None:
        return CandidateMovement.UNKNOWN
    if not legacy_top and adopted_top:
        return CandidateMovement.NEW_TOP_N
    if legacy_top and not adopted_top:
        return CandidateMovement.DROPPED_FROM_TOP_N
    if metric.rank_delta is not None and metric.rank_delta < 0:
        return CandidateMovement.PROMOTED
    if metric.rank_delta is not None and metric.rank_delta > 0:
        return CandidateMovement.DEMOTED
    return CandidateMovement.UNCHANGED


def _mean(values: list[Decimal | int]) -> Decimal | None:
    if not values:
        return None
    return sum((Decimal(value) for value in values), Decimal("0")) / Decimal(len(values))


def _text_or_none(value: Decimal | None) -> str | None:
    return None if value is None else format(value.normalize(), "f")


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
