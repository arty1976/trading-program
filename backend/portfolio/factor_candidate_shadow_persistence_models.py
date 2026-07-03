"""P8O candidate shadow validation persistence, rollout, and review models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.factor_candidate_shadow_models import (
    CandidateShadowMetric,
    FactorCandidateShadowEvidence,
)


KIS_CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION = "p8o.v1"


class CandidateShadowReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class CandidateShadowPersistenceStatus(StrEnum):
    ROLLOUT_REVIEW_CANDIDATE = "ROLLOUT_REVIEW_CANDIDATE"
    ROLLOUT_BLOCKED = "ROLLOUT_BLOCKED"
    REVIEW_ONLY = "REVIEW_ONLY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class SymbolMovement(StrEnum):
    PROMOTED = "PROMOTED"
    DEMOTED = "DEMOTED"
    UNCHANGED = "UNCHANGED"
    NEW_TOP_N = "NEW_TOP_N"
    DROPPED_FROM_TOP_N = "DROPPED_FROM_TOP_N"
    UNKNOWN = "UNKNOWN"


class CandidateShadowReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^CSRR-[0-9a-f]{24}$")
    schema_version: str = KIS_CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION
    shadow_validation_id: str = Field(min_length=1, max_length=120)
    operator_name: str = Field(min_length=1, max_length=120)
    decision: CandidateShadowReviewDecision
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
    def validate_identifier(self) -> "CandidateShadowReview":
        expected = "CSRR-" + candidate_shadow_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("candidate shadow review ID mismatch")
        return self


class CandidateShadowPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    shadow_validation_id: str = Field(min_length=1, max_length=120)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


class StoredCandidateShadowEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: FactorCandidateShadowEvidence
    reviews: list[CandidateShadowReview] = Field(default_factory=list)
    evidence_status: CandidateShadowPersistenceStatus
    persisted_at: datetime


# ---------------------------------------------------------------------------
# Column helpers
# ---------------------------------------------------------------------------

def _text(value: Any) -> str:
    return format(Decimal(str(value)).normalize(), "f")


def classify_movement(
    metric: CandidateShadowMetric, top_n: int
) -> SymbolMovement:
    legacy_in = metric.legacy_rank <= top_n
    if metric.adopted_rank is None:
        return SymbolMovement.UNKNOWN
    adopted_in = metric.adopted_rank <= top_n
    if not legacy_in and adopted_in:
        return SymbolMovement.NEW_TOP_N
    if legacy_in and not adopted_in:
        return SymbolMovement.DROPPED_FROM_TOP_N
    if metric.rank_delta is not None and metric.rank_delta < 0:
        return SymbolMovement.PROMOTED
    if metric.rank_delta is not None and metric.rank_delta > 0:
        return SymbolMovement.DEMOTED
    return SymbolMovement.UNCHANGED


def shadow_row_fingerprint_payload(
    metric: CandidateShadowMetric, *, top_n: int
) -> dict[str, Any]:
    return {
        "symbol": metric.symbol,
        "sector": metric.sector,
        "legacy_score": _text(metric.legacy_score),
        "adopted_score": _text(metric.adopted_score) if metric.adopted_score is not None else None,
        "score_delta": _text(metric.score_delta) if metric.score_delta is not None else None,
        "legacy_rank": metric.legacy_rank,
        "adopted_rank": metric.adopted_rank,
        "rank_delta": metric.rank_delta,
        "legacy_in_top_n": metric.legacy_rank <= top_n,
        "adopted_in_top_n": (metric.adopted_rank <= top_n) if metric.adopted_rank is not None else False,
        "movement": classify_movement(metric, top_n).value,
    }


def shadow_row_fingerprint(metric: CandidateShadowMetric, *, top_n: int) -> str:
    return paper_fingerprint(shadow_row_fingerprint_payload(metric, top_n=top_n))


def sector_shift_fingerprint_payload(
    sector: str,
    legacy_top_n_count: int,
    adopted_top_n_count: int,
) -> dict[str, Any]:
    return {
        "sector": sector,
        "legacy_top_n_count": legacy_top_n_count,
        "adopted_top_n_count": adopted_top_n_count,
        "count_delta": adopted_top_n_count - legacy_top_n_count,
    }


def sector_shift_fingerprint(
    sector: str,
    legacy_top_n_count: int,
    adopted_top_n_count: int,
) -> str:
    return paper_fingerprint(
        sector_shift_fingerprint_payload(sector, legacy_top_n_count, adopted_top_n_count)
    )


def shadow_validation_columns(
    evidence: FactorCandidateShadowEvidence,
) -> dict[str, Any]:
    metrics = evidence.symbol_metrics
    abs_score_deltas = [
        abs(m.score_delta) for m in metrics if m.score_delta is not None
    ]
    abs_rank_deltas = [
        abs(m.rank_delta) for m in metrics if m.rank_delta is not None
    ]
    sector_shifts = evidence.sector_distribution_shift
    sector_shift_count: int | None = None
    if sector_shifts is not None:
        sector_shift_count = sum(abs(v) for v in sector_shifts.values())
    top_n_overlap_ratio: str | None = None
    if evidence.top_n_overlap is not None and evidence.top_n > 0:
        top_n_overlap_ratio = _text(
            Decimal(evidence.top_n_overlap) / Decimal(evidence.top_n)
        )
    return {
        "shadow_validation_id": evidence.validation_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "adoption_id": evidence.adoption_id,
        "policy_fingerprint": evidence.policy_fingerprint,
        "as_of_date": evidence.as_of_date,
        "candidate_count": evidence.candidate_count,
        "changed_symbol_count": evidence.changed_symbol_count,
        "top_n": evidence.top_n,
        "top_n_overlap_count": evidence.top_n_overlap,
        "top_n_overlap_ratio": top_n_overlap_ratio,
        "max_abs_score_delta": _text(max(abs_score_deltas)) if abs_score_deltas else None,
        "max_abs_rank_delta": max(abs_rank_deltas) if abs_rank_deltas else None,
        "mean_abs_score_delta": (
            _text(sum(abs_score_deltas) / len(abs_score_deltas))
            if abs_score_deltas
            else None
        ),
        "mean_abs_rank_delta": (
            _text(Decimal(sum(abs_rank_deltas)) / Decimal(len(abs_rank_deltas)))
            if abs_rank_deltas
            else None
        ),
        "sector_shift_count": sector_shift_count,
        "input_fingerprint": evidence.input_fingerprint,
        "legacy_output_fingerprint": evidence.legacy_output_fingerprint,
        "adopted_output_fingerprint": evidence.adopted_output_fingerprint,
        "output_fingerprint": evidence.output_fingerprint,
    }


def shadow_row_columns(
    metric: CandidateShadowMetric, *, top_n: int
) -> dict[str, Any]:
    return {
        "symbol": metric.symbol,
        "sector": metric.sector,
        "legacy_score": _text(metric.legacy_score),
        "adopted_score": _text(metric.adopted_score) if metric.adopted_score is not None else None,
        "score_delta": _text(metric.score_delta) if metric.score_delta is not None else None,
        "legacy_rank": metric.legacy_rank,
        "adopted_rank": metric.adopted_rank,
        "rank_delta": metric.rank_delta,
        "legacy_in_top_n": metric.legacy_rank <= top_n,
        "adopted_in_top_n": (metric.adopted_rank <= top_n) if metric.adopted_rank is not None else False,
        "movement": classify_movement(metric, top_n).value,
        "row_fingerprint": shadow_row_fingerprint(metric, top_n=top_n),
    }


def sector_shift_columns(
    sector: str,
    legacy_top_n_count: int,
    adopted_top_n_count: int,
) -> dict[str, Any]:
    return {
        "sector": sector,
        "legacy_top_n_count": legacy_top_n_count,
        "adopted_top_n_count": adopted_top_n_count,
        "count_delta": adopted_top_n_count - legacy_top_n_count,
        "shift_fingerprint": sector_shift_fingerprint(
            sector, legacy_top_n_count, adopted_top_n_count
        ),
    }


def shadow_evidence_storage_payload(
    evidence: FactorCandidateShadowEvidence,
) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def shadow_evidence_from_storage_payload(
    payload: dict[str, Any],
) -> FactorCandidateShadowEvidence:
    return FactorCandidateShadowEvidence.model_validate(_jsonable(dict(payload)))


def _false_flags(evidence: FactorCandidateShadowEvidence) -> dict[str, bool]:
    keys = (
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
    )
    return {key: getattr(evidence, key) for key in keys}


def candidate_shadow_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", KIS_CANDIDATE_SHADOW_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def compute_sector_shift_data(
    evidence: FactorCandidateShadowEvidence,
) -> list[dict[str, Any]]:
    if evidence.sector_distribution_shift is None:
        return []
    metrics = evidence.symbol_metrics
    legacy_ranks = {m.symbol: m.legacy_rank for m in metrics}
    adopted_ranks = {m.symbol: m.adopted_rank for m in metrics}
    sectors = {m.symbol: m.sector for m in metrics}
    top_n = evidence.top_n
    results: list[dict[str, Any]] = []
    for sector_name in sorted(evidence.sector_distribution_shift):
        legacy_count = sum(
            1
            for sym, rank in legacy_ranks.items()
            if rank <= top_n and sectors[sym] == sector_name
        )
        adopted_count = sum(
            1
            for sym, rank in adopted_ranks.items()
            if rank is not None and rank <= top_n and sectors[sym] == sector_name
        )
        results.append(
            sector_shift_columns(sector_name, legacy_count, adopted_count)
        )
    return results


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
