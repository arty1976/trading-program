"""P5C factor snapshot and market-regime schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


FACTOR_SCHEMA_VERSION = "p5c.v1"


class FactorQualityStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class FactorName(StrEnum):
    VALUE = "value"
    MOMENTUM = "momentum"
    QUALITY = "quality"
    LOW_VOLATILITY = "low_volatility"
    LIQUIDITY = "liquidity"
    TRADING_VALUE_FLOW = "trading_value_flow"


class MarketRegime(StrEnum):
    RISK_ON = "RISK_ON"
    NEUTRAL = "NEUTRAL"
    RISK_OFF = "RISK_OFF"
    CRISIS = "CRISIS"


class FactorReasonCode(StrEnum):
    UNIVERSE_NOT_PASS = "UNIVERSE_NOT_PASS"
    FACTOR_INPUT_MISSING = "FACTOR_INPUT_MISSING"
    FACTOR_INPUT_STALE = "FACTOR_INPUT_STALE"
    FACTOR_INPUT_NETWORK_FORBIDDEN = "FACTOR_INPUT_NETWORK_FORBIDDEN"
    PRICE_HISTORY_MISSING = "PRICE_HISTORY_MISSING"
    PRICE_HISTORY_TOO_SHORT = "PRICE_HISTORY_TOO_SHORT"
    PRICE_HISTORY_STALE = "PRICE_HISTORY_STALE"
    PRICE_FIELD_INVALID = "PRICE_FIELD_INVALID"
    VOLUME_FIELD_INVALID = "VOLUME_FIELD_INVALID"
    TRADING_VALUE_FIELD_INVALID = "TRADING_VALUE_FIELD_INVALID"
    FINANCIAL_FIELD_MISSING = "FINANCIAL_FIELD_MISSING"
    MARKET_REGIME_INPUT_MISSING = "MARKET_REGIME_INPUT_MISSING"
    MARKET_REGIME_RISK_ON = "MARKET_REGIME_RISK_ON"
    MARKET_REGIME_NEUTRAL = "MARKET_REGIME_NEUTRAL"
    MARKET_REGIME_RISK_OFF = "MARKET_REGIME_RISK_OFF"
    MARKET_REGIME_CRISIS = "MARKET_REGIME_CRISIS"
    VALUE_ATTRACTIVE = "VALUE_ATTRACTIVE"
    VALUE_NEUTRAL = "VALUE_NEUTRAL"
    VALUE_EXPENSIVE = "VALUE_EXPENSIVE"
    MOMENTUM_POSITIVE = "MOMENTUM_POSITIVE"
    MOMENTUM_NEUTRAL = "MOMENTUM_NEUTRAL"
    MOMENTUM_NEGATIVE = "MOMENTUM_NEGATIVE"
    QUALITY_STRONG = "QUALITY_STRONG"
    QUALITY_WEAK = "QUALITY_WEAK"
    LOW_VOLATILITY_FAVORABLE = "LOW_VOLATILITY_FAVORABLE"
    LOW_VOLATILITY_RISKY = "LOW_VOLATILITY_RISKY"
    LIQUIDITY_STRONG = "LIQUIDITY_STRONG"
    LIQUIDITY_WEAK = "LIQUIDITY_WEAK"
    FLOW_POSITIVE = "FLOW_POSITIVE"
    FLOW_NEUTRAL = "FLOW_NEUTRAL"
    FLOW_NEGATIVE = "FLOW_NEGATIVE"


FACTOR_REASON_DESCRIPTIONS: dict[FactorReasonCode, str] = {
    FactorReasonCode.UNIVERSE_NOT_PASS: "Universe snapshot is not PASS",
    FactorReasonCode.FACTOR_INPUT_MISSING: "Required factor input is missing",
    FactorReasonCode.FACTOR_INPUT_STALE: "Required factor input is stale",
    FactorReasonCode.FACTOR_INPUT_NETWORK_FORBIDDEN: (
        "Network-backed input is forbidden for this factor run"
    ),
    FactorReasonCode.PRICE_HISTORY_MISSING: "Required price history is missing",
    FactorReasonCode.PRICE_HISTORY_TOO_SHORT: "Price history is too short",
    FactorReasonCode.PRICE_HISTORY_STALE: "Price history latest date is stale",
    FactorReasonCode.PRICE_FIELD_INVALID: "Required price field is invalid",
    FactorReasonCode.VOLUME_FIELD_INVALID: "Required volume field is invalid",
    FactorReasonCode.TRADING_VALUE_FIELD_INVALID: (
        "Required trading value field is invalid"
    ),
    FactorReasonCode.FINANCIAL_FIELD_MISSING: "Required financial field is missing",
    FactorReasonCode.MARKET_REGIME_INPUT_MISSING: (
        "Required market regime input is missing"
    ),
    FactorReasonCode.MARKET_REGIME_RISK_ON: "Market regime is risk-on",
    FactorReasonCode.MARKET_REGIME_NEUTRAL: "Market regime is neutral",
    FactorReasonCode.MARKET_REGIME_RISK_OFF: "Market regime is risk-off",
    FactorReasonCode.MARKET_REGIME_CRISIS: "Market regime is crisis",
    FactorReasonCode.VALUE_ATTRACTIVE: "Value factor is attractive",
    FactorReasonCode.VALUE_NEUTRAL: "Value factor is neutral",
    FactorReasonCode.VALUE_EXPENSIVE: "Value factor is expensive",
    FactorReasonCode.MOMENTUM_POSITIVE: "Momentum factor is positive",
    FactorReasonCode.MOMENTUM_NEUTRAL: "Momentum factor is neutral",
    FactorReasonCode.MOMENTUM_NEGATIVE: "Momentum factor is negative",
    FactorReasonCode.QUALITY_STRONG: "Quality factor is strong",
    FactorReasonCode.QUALITY_WEAK: "Quality factor is weak",
    FactorReasonCode.LOW_VOLATILITY_FAVORABLE: "Low-volatility factor is favorable",
    FactorReasonCode.LOW_VOLATILITY_RISKY: "Low-volatility factor is risky",
    FactorReasonCode.LIQUIDITY_STRONG: "Liquidity factor is strong",
    FactorReasonCode.LIQUIDITY_WEAK: "Liquidity factor is weak",
    FactorReasonCode.FLOW_POSITIVE: "Trading-value and supply flow is positive",
    FactorReasonCode.FLOW_NEUTRAL: "Trading-value and supply flow is neutral",
    FactorReasonCode.FLOW_NEGATIVE: "Trading-value and supply flow is negative",
}


class FactorPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    minimum_history_points: int = Field(default=3, ge=2)
    minimum_average_trading_value: Decimal = Field(
        default=Decimal("1000000000"),
        ge=0,
    )
    favorable_volatility_threshold: Decimal = Field(default=Decimal("0.025"), gt=0)
    crisis_volatility_threshold: Decimal = Field(default=Decimal("0.05"), gt=0)
    allow_network_calls: bool = False


class FactorScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    factor: FactorName
    score: Decimal = Field(ge=0, le=1)
    quality_status: FactorQualityStatus = FactorQualityStatus.PASS
    reason_codes: list[FactorReasonCode] = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[FactorReasonCode],
    ) -> list[FactorReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @model_validator(mode="after")
    def validate_pass_score(self) -> "FactorScore":
        if self.quality_status is FactorQualityStatus.PASS and not self.reason_codes:
            raise ValueError("PASS factor score must include reason codes")
        return self


class MarketRegimeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date
    created_at: datetime
    quality_status: FactorQualityStatus = FactorQualityStatus.PASS
    regime: MarketRegime
    regime_score: Decimal = Field(ge=-1, le=1)
    reason_codes: list[FactorReasonCode] = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Market regime created_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[FactorReasonCode],
    ) -> list[FactorReasonCode]:
        return sorted(set(value), key=lambda item: item.value)


class CandidateFactorEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    rank: int = Field(ge=1)
    composite_score: Decimal = Field(ge=0, le=1)
    factor_scores: dict[FactorName, Decimal]
    reason_codes: list[FactorReasonCode] = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)
    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    factor_snapshot_id: str = Field(min_length=1, max_length=100)
    market_regime: MarketRegime

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[FactorReasonCode],
    ) -> list[FactorReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @model_validator(mode="after")
    def validate_factor_coverage(self) -> "CandidateFactorEvidence":
        missing = set(FactorName) - set(self.factor_scores)
        if missing:
            missing_names = sorted(item.value for item in missing)
            raise ValueError(f"Candidate factor evidence missing factors: {missing_names}")
        return self


class FactorBuildManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=100)
    schema_version: str = FACTOR_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    status: FactorQualityStatus
    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    input_fingerprints: dict[str, str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    symbol_count: int = Field(ge=0)
    factor_score_count: int = Field(ge=0)
    candidate_count: int = Field(ge=0)
    market_regime: MarketRegime
    reason_counts: dict[str, int]
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Factor manifest created_at must be timezone-aware")
        return value


class FactorSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=100)
    schema_version: str = FACTOR_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    quality_status: FactorQualityStatus
    scores: list[FactorScore]
    market_regime: MarketRegimeSnapshot
    candidates: list[CandidateFactorEvidence]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: FactorBuildManifest

    @property
    def symbols(self) -> list[str]:
        return sorted({score.symbol for score in self.scores})

    @model_validator(mode="after")
    def validate_snapshot(self) -> "FactorSnapshot":
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Factor snapshot created_at must be timezone-aware")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Factor manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Factor manifest output fingerprint mismatch")
        if self.manifest.universe_snapshot_id != self.universe_snapshot_id:
            raise ValueError("Factor manifest universe_snapshot_id mismatch")
        if (
            self.manifest.universe_output_fingerprint
            != self.universe_output_fingerprint
        ):
            raise ValueError("Factor manifest universe fingerprint mismatch")
        if self.manifest.factor_score_count != len(self.scores):
            raise ValueError("Factor manifest score count mismatch")
        if self.manifest.candidate_count != len(self.candidates):
            raise ValueError("Factor manifest candidate count mismatch")
        if self.quality_status is FactorQualityStatus.PASS:
            if self.errors:
                raise ValueError("PASS factor snapshot cannot contain errors")
            if not self.candidates:
                raise ValueError("PASS factor snapshot must include candidates")
        return self
