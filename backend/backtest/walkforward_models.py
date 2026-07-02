"""Typed evidence models for the fixture-only P8J walk-forward boundary."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.backtest.models import BacktestConfig, _jsonable, assert_backtest_safe
from backend.backtest.synthetic_data import SyntheticDataConfig
from backend.paper_trading.ledger_models import paper_fingerprint


WALKFORWARD_SCHEMA_VERSION = "p8j.v1"

# Default sensitivity axes kept to the five highest-signal parameters so a full
# sweep stays within a few dozen backtests.
DEFAULT_SENSITIVITY_PARAMETERS = (
    "stop_loss_pct",
    "take_profit_pct",
    "trailing_stop_pct",
    "slippage_bps",
    "target_weight_cap",
)
SENSITIVITY_PARAMETERS = (
    "stop_loss_pct",
    "take_profit_pct",
    "trailing_stop_pct",
    "max_holding_days",
    "score_decay_exit_threshold",
    "slippage_bps",
    "target_weight_cap",
    "max_position_count",
)


class SplitMode(StrEnum):
    ROLLING = "ROLLING"
    ANCHORED = "ANCHORED"


class WalkForwardStatus(StrEnum):
    ROBUST = "ROBUST"
    FRAGILE = "FRAGILE"
    FAIL = "FAIL"


class RobustnessThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_oos_sharpe: Decimal = Decimal("0")
    max_sharpe_degradation_pct: Decimal = Field(default=Decimal("0.5"))
    min_oos_positive_split_ratio: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)
    fragile_return_threshold: Decimal = Field(default=Decimal("0.5"), gt=0)


class SplitMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    total_return_pct: Decimal
    cagr: Decimal
    sharpe: Decimal
    sortino: Decimal
    max_drawdown: Decimal = Field(le=0)
    turnover: Decimal = Field(ge=0)
    win_rate: Decimal = Field(ge=0, le=1)
    rank_ic: Decimal
    valid_ic_days: int = Field(ge=0)
    trade_count: int = Field(ge=0)


class WalkForwardSplit(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    split_index: int = Field(ge=0)
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    train_result_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    test_result_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    train_metrics: SplitMetrics
    test_metrics: SplitMetrics
    sharpe_degradation_pct: Decimal
    return_delta: Decimal
    mdd_delta: Decimal
    oos_positive: bool

    @model_validator(mode="after")
    def validate_windows(self) -> "WalkForwardSplit":
        if self.train_end < self.train_start:
            raise ValueError("train_end must not precede train_start")
        if self.test_end < self.test_start:
            raise ValueError("test_end must not precede test_start")
        if self.test_start <= self.train_end:
            raise ValueError("test window must not overlap the train window")
        return self


class SensitivityPoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    parameter_value: str = Field(min_length=1, max_length=40)
    result_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    sharpe: Decimal
    total_return_pct: Decimal
    max_drawdown: Decimal = Field(le=0)


class SensitivityAxis(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    parameter_name: str = Field(min_length=1, max_length=60)
    points: list[SensitivityPoint] = Field(min_length=2)
    sharpe_range: Decimal = Field(ge=0)
    sharpe_std: Decimal = Field(ge=0)
    total_return_range: Decimal = Field(ge=0)
    monotonic_sharpe: bool
    fragile: bool
    fragile_reason: str = Field(default="", max_length=120)


class WalkForwardConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    walkforward_id: str = Field(min_length=1, max_length=120)
    seed: int = Field(ge=0)
    dataset_config: SyntheticDataConfig
    base_backtest_config: BacktestConfig
    split_mode: SplitMode
    train_days: int = Field(default=120, ge=5, le=2000)
    test_days: int = Field(default=60, ge=5, le=2000)
    step_days: int = Field(default=60, ge=1, le=2000)
    min_splits: int = Field(default=3, ge=1, le=100)
    thresholds: RobustnessThresholds = Field(default_factory=RobustnessThresholds)
    sensitivity_parameters: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SENSITIVITY_PARAMETERS)
    )
    sensitivity_grid_points: int = Field(default=5, ge=2, le=15)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("sensitivity_parameters")
    @classmethod
    def validate_parameters(cls, value: list[str]) -> list[str]:
        unknown = [item for item in value if item not in SENSITIVITY_PARAMETERS]
        if unknown:
            raise ValueError(f"unknown sensitivity parameters: {sorted(unknown)}")
        if not value:
            raise ValueError("at least one sensitivity parameter is required")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_config(self) -> "WalkForwardConfig":
        if self.seed != self.dataset_config.seed:
            raise ValueError("seed must equal dataset_config.seed")
        fingerprint = walkforward_config_fingerprint(self)
        if self.output_fingerprint is not None and self.output_fingerprint != fingerprint:
            raise ValueError("walk-forward config fingerprint mismatch")
        return self


class WalkForwardEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    walkforward_id: str = Field(pattern=r"^WFR-[0-9a-f]{24}$")
    schema_version: str = WALKFORWARD_SCHEMA_VERSION
    status: WalkForwardStatus
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    dataset_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    split_mode: SplitMode
    splits: list[WalkForwardSplit]
    sensitivity_axes: list[SensitivityAxis]
    valid_split_count: int = Field(ge=0)
    mean_oos_sharpe: Decimal
    median_oos_sharpe: Decimal
    oos_positive_split_ratio: Decimal = Field(ge=0, le=1)
    mean_sharpe_degradation_pct: Decimal
    fragile_axis_count: int = Field(ge=0)
    fragile_axes: list[str]
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str] = Field(default_factory=list)
    next_step_recommendation: str = "P8I_PERSISTENCE_REVIEW_ONLY"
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

    @field_validator("reason_codes", "missing_inputs")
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
    def validate_evidence(self) -> "WalkForwardEvidence":
        if self.valid_split_count != len(self.splits):
            raise ValueError("valid_split_count must match recorded splits")
        if self.fragile_axis_count != len(self.fragile_axes):
            raise ValueError("fragile_axis_count must match fragile_axes")
        if self.status is WalkForwardStatus.FAIL and not self.missing_inputs and not any(
            code.startswith("P8J_INSUFFICIENT") or code.startswith("P8J_DATASET")
            for code in self.reason_codes
        ):
            raise ValueError("FAIL requires a fail reason")
        fingerprint = walkforward_evidence_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("walk-forward evidence fingerprint mismatch")
        if self.walkforward_id != "WFR-" + fingerprint[:24]:
            raise ValueError("walk-forward evidence ID mismatch")
        return self


def walkforward_config_fingerprint(
    config: WalkForwardConfig | dict[str, Any],
) -> str:
    payload = (
        config.model_dump(mode="json")
        if isinstance(config, BaseModel)
        else dict(config)
    )
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def walkforward_evidence_fingerprint(
    evidence: WalkForwardEvidence | dict[str, Any],
) -> str:
    payload = (
        evidence.model_dump(mode="python")
        if isinstance(evidence, BaseModel)
        else dict(evidence)
    )
    payload.setdefault("schema_version", WALKFORWARD_SCHEMA_VERSION)
    for key in ("walkforward_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def assert_walkforward_safe(value: Any, *, path: str = "root") -> None:
    assert_backtest_safe(value, path=path)
