"""Typed evidence models for the P8K factor scoring improvement comparison."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.backtest.models import BacktestConfig, _jsonable, assert_backtest_safe
from backend.backtest.factor_scoring import FactorScoringPolicy
from backend.backtest.synthetic_data import MultiFactorDataConfig
from backend.backtest.walkforward_models import RobustnessThresholds, SplitMode
from backend.paper_trading.ledger_models import paper_fingerprint


FACTOR_COMPARISON_SCHEMA_VERSION = "p8k.v1"


class ComparisonStatus(StrEnum):
    IMPROVED = "IMPROVED"
    NOT_IMPROVED = "NOT_IMPROVED"
    FAIL = "FAIL"


class ComparisonThresholds(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_oos_sharpe_delta: Decimal = Decimal("0")
    require_no_worse_oos_positive_ratio: bool = True
    require_no_more_fragile_axes: bool = True
    min_rank_ic_delta: Decimal = Decimal("0")
    min_improved_seed_ratio: Decimal = Field(default=Decimal("0.67"), ge=0, le=1)


class WalkForwardTemplate(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    split_mode: SplitMode = SplitMode.ROLLING
    train_days: int = Field(default=120, ge=5, le=2000)
    test_days: int = Field(default=60, ge=5, le=2000)
    step_days: int = Field(default=60, ge=1, le=2000)
    min_splits: int = Field(default=2, ge=1, le=100)
    thresholds: RobustnessThresholds = Field(default_factory=RobustnessThresholds)
    sensitivity_parameters: list[str] = Field(
        default_factory=lambda: ["stop_loss_pct", "slippage_bps"]
    )
    sensitivity_grid_points: int = Field(default=3, ge=2, le=15)


class SeedComparisonResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    seed: int = Field(ge=0)
    dataset_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_walkforward_id: str = Field(pattern=r"^WFR-[0-9a-f]{24}$")
    improved_walkforward_id: str = Field(pattern=r"^WFR-[0-9a-f]{24}$")
    baseline_mean_oos_sharpe: Decimal
    improved_mean_oos_sharpe: Decimal
    oos_sharpe_delta: Decimal
    baseline_oos_positive_ratio: Decimal = Field(ge=0, le=1)
    improved_oos_positive_ratio: Decimal = Field(ge=0, le=1)
    baseline_fragile_axis_count: int = Field(ge=0)
    improved_fragile_axis_count: int = Field(ge=0)
    baseline_composite_rank_ic: Decimal
    improved_composite_rank_ic: Decimal
    rank_ic_delta: Decimal
    improved: bool


class FactorIcRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    factor_name: str = Field(min_length=1, max_length=60)
    mean_rank_ic: Decimal
    baseline_weight: Decimal = Field(ge=0)
    improved_weight: Decimal = Field(ge=0)
    valid_days: int = Field(ge=0)


class FactorComparisonConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    comparison_id: str = Field(min_length=1, max_length=120)
    seeds: list[int] = Field(min_length=1)
    multifactor_config: MultiFactorDataConfig
    baseline_policy: FactorScoringPolicy
    improved_policy: FactorScoringPolicy
    base_backtest_config: BacktestConfig
    walkforward_template: WalkForwardTemplate = Field(default_factory=WalkForwardTemplate)
    judgment: ComparisonThresholds = Field(default_factory=ComparisonThresholds)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("seeds")
    @classmethod
    def validate_seeds(cls, value: list[int]) -> list[int]:
        if any(seed < 0 for seed in value):
            raise ValueError("seeds must be non-negative")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def validate_config(self) -> "FactorComparisonConfig":
        if set(self.baseline_policy.factor_weights) != set(
            self.multifactor_config.factor_specs
        ):
            raise ValueError("baseline policy weights must cover every factor")
        if set(self.improved_policy.factor_weights) != set(
            self.multifactor_config.factor_specs
        ):
            raise ValueError("improved policy weights must cover every factor")
        fingerprint = factor_comparison_config_fingerprint(self)
        if self.output_fingerprint is not None and self.output_fingerprint != fingerprint:
            raise ValueError("factor comparison config fingerprint mismatch")
        return self


class FactorScoringComparisonEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    comparison_id: str = Field(pattern=r"^FSC-[0-9a-f]{24}$")
    schema_version: str = FACTOR_COMPARISON_SCHEMA_VERSION
    status: ComparisonStatus
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    improved_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    improved_policy: FactorScoringPolicy
    dataset_config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    seed_results: list[SeedComparisonResult]
    factor_ic_table: list[FactorIcRow]
    seed_count: int = Field(ge=0)
    improved_seed_count: int = Field(ge=0)
    improved_seed_ratio: Decimal = Field(ge=0, le=1)
    mean_oos_sharpe_delta: Decimal
    mean_rank_ic_delta: Decimal
    reason_codes: list[str] = Field(min_length=1)
    missing_inputs: list[str] = Field(default_factory=list)
    next_step_recommendation: str = "P8L_PRODUCTION_ADOPTION_REVIEW_ONLY"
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
    def validate_evidence(self) -> "FactorScoringComparisonEvidence":
        from backend.backtest.factor_scoring import factor_scoring_policy_fingerprint

        if factor_scoring_policy_fingerprint(self.improved_policy) != self.improved_policy_fingerprint:
            raise ValueError("improved factor scoring policy fingerprint mismatch")
        if self.seed_count != len(self.seed_results):
            raise ValueError("seed_count must match seed_results")
        if self.improved_seed_count != sum(
            item.improved for item in self.seed_results
        ):
            raise ValueError("improved_seed_count must match seed results")
        fingerprint = factor_comparison_evidence_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("factor comparison evidence fingerprint mismatch")
        if self.comparison_id != "FSC-" + fingerprint[:24]:
            raise ValueError("factor comparison evidence ID mismatch")
        return self


def factor_comparison_config_fingerprint(
    config: FactorComparisonConfig | dict[str, Any],
) -> str:
    payload = (
        config.model_dump(mode="json")
        if isinstance(config, BaseModel)
        else dict(config)
    )
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def factor_comparison_evidence_fingerprint(
    evidence: FactorScoringComparisonEvidence | dict[str, Any],
) -> str:
    payload = (
        evidence.model_dump(mode="python")
        if isinstance(evidence, BaseModel)
        else dict(evidence)
    )
    payload.setdefault("schema_version", FACTOR_COMPARISON_SCHEMA_VERSION)
    for key in ("comparison_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


def assert_factor_comparison_safe(value: Any, *, path: str = "root") -> None:
    assert_backtest_safe(value, path=path)
