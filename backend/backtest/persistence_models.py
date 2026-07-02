"""P8I durable backtest / walk-forward persistence and review models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.backtest.models import BacktestResult
from backend.backtest.walkforward_models import (
    SensitivityAxis,
    WalkForwardEvidence,
    WalkForwardSplit,
)
from backend.paper_trading.ledger_models import paper_fingerprint


KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION = "p8i.v1"


class WalkForwardReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class WalkForwardPersistenceStatus(StrEnum):
    PROMOTION_CANDIDATE = "PROMOTION_CANDIDATE"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class WalkForwardReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^WFRR-[0-9a-f]{24}$")
    schema_version: str = KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION
    walkforward_id: str = Field(pattern=r"^WFR-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: WalkForwardReviewDecision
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
    def validate_identifier(self) -> "WalkForwardReview":
        expected = "WFRR-" + walkforward_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("walk-forward review ID mismatch")
        return self


class StoredBacktestResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    result: BacktestResult
    persisted_at: datetime


class BacktestPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    result_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    backtest_id: str
    source_status: str
    stored: bool
    idempotent: bool


class StoredWalkForwardEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: WalkForwardEvidence
    reviews: list[WalkForwardReview] = Field(default_factory=list)
    evidence_status: WalkForwardPersistenceStatus
    persisted_at: datetime


class WalkForwardPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    walkforward_id: str = Field(pattern=r"^WFR-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


def backtest_result_columns(result: BacktestResult) -> dict[str, Any]:
    return {
        "result_id": result.output_fingerprint,
        "backtest_id": result.backtest_id,
        "schema_version": result.schema_version,
        "status": result.status.value,
        "config_fingerprint": result.config_fingerprint,
        "data_fingerprint": result.data_fingerprint,
        "output_fingerprint": result.output_fingerprint,
        "total_return_pct": _text(result.total_return_pct),
        "cagr": _text(result.cagr),
        "sharpe": _text(result.sharpe),
        "sortino": _text(result.sortino),
        "max_drawdown": _text(result.max_drawdown),
        "win_rate": _text(result.win_rate),
        "turnover": _text(result.turnover),
        "factor_ic": _text(result.factor_ic),
        "trade_count": result.trade_count,
    }


def walkforward_evidence_columns(evidence: WalkForwardEvidence) -> dict[str, Any]:
    return {
        "walkforward_id": evidence.walkforward_id,
        "schema_version": evidence.schema_version,
        "status": evidence.status.value,
        "split_mode": evidence.split_mode.value,
        "config_fingerprint": evidence.config_fingerprint,
        "dataset_fingerprint": evidence.dataset_fingerprint,
        "output_fingerprint": evidence.output_fingerprint,
        "valid_split_count": evidence.valid_split_count,
        "mean_oos_sharpe": _text(evidence.mean_oos_sharpe),
        "oos_positive_split_ratio": _text(evidence.oos_positive_split_ratio),
        "mean_sharpe_degradation_pct": _text(evidence.mean_sharpe_degradation_pct),
        "fragile_axis_count": evidence.fragile_axis_count,
    }


def walkforward_split_columns(split: WalkForwardSplit) -> dict[str, Any]:
    return {
        "split_index": split.split_index,
        "train_start": split.train_start,
        "train_end": split.train_end,
        "test_start": split.test_start,
        "test_end": split.test_end,
        "train_result_fingerprint": split.train_result_fingerprint,
        "test_result_fingerprint": split.test_result_fingerprint,
        "is_sharpe": _text(split.train_metrics.sharpe),
        "oos_sharpe": _text(split.test_metrics.sharpe),
        "sharpe_degradation_pct": _text(split.sharpe_degradation_pct),
        "oos_positive": split.oos_positive,
    }


def walkforward_axis_columns(axis: SensitivityAxis) -> dict[str, Any]:
    return {
        "parameter_name": axis.parameter_name,
        "fragile": axis.fragile,
        "fragile_reason": axis.fragile_reason,
        "sharpe_range": _text(axis.sharpe_range),
        "total_return_range": _text(axis.total_return_range),
    }


def backtest_result_storage_payload(result: BacktestResult) -> dict[str, Any]:
    return result.model_dump(mode="json")


def backtest_result_from_storage_payload(payload: dict[str, Any]) -> BacktestResult:
    return BacktestResult.model_validate(_jsonable(dict(payload)))


def walkforward_evidence_storage_payload(evidence: WalkForwardEvidence) -> dict[str, Any]:
    return evidence.model_dump(mode="json")


def walkforward_evidence_from_storage_payload(payload: dict[str, Any]) -> WalkForwardEvidence:
    return WalkForwardEvidence.model_validate(_jsonable(dict(payload)))


def walkforward_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault("schema_version", KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("review_id", None)
    return paper_fingerprint(payload)


def _text(value: Any) -> str:
    return format(Decimal(str(value)).normalize(), "f")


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
