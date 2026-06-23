"""P5E strategy selection and portfolio target-weight schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.ai.candidate_evidence_models import assert_safe_evidence
from backend.data.factor_models import MarketRegime


TARGET_WEIGHT_SCHEMA_VERSION = "p5e.v1"
AI_DECISION_SCHEMA_ID = "docs/schemas/ai_decision.schema.json"


class PortfolioTargetStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class AllocationReasonCode(StrEnum):
    CANDIDATE_EVIDENCE_NOT_PASS = "CANDIDATE_EVIDENCE_NOT_PASS"
    MARKET_REGIME_CRISIS = "MARKET_REGIME_CRISIS"
    LINEAGE_NOT_PASS = "LINEAGE_NOT_PASS"
    NO_TARGET_CANDIDATES = "NO_TARGET_CANDIDATES"
    SCORE_RANK_ALLOCATION = "SCORE_RANK_ALLOCATION"
    REGIME_GROSS_EXPOSURE_CAP = "REGIME_GROSS_EXPOSURE_CAP"
    POSITION_MAX_WEIGHT_CAP = "POSITION_MAX_WEIGHT_CAP"
    MIN_CASH_BUFFER_RESERVED = "MIN_CASH_BUFFER_RESERVED"
    LIQUIDITY_CAP_APPLIED = "LIQUIDITY_CAP_APPLIED"
    SECTOR_CONCENTRATION_CAP = "SECTOR_CONCENTRATION_CAP"
    THEME_CONCENTRATION_CAP = "THEME_CONCENTRATION_CAP"
    TARGET_WEIGHT_ZERO = "TARGET_WEIGHT_ZERO"
    TARGET_WEIGHT_EVIDENCE_READY = "TARGET_WEIGHT_EVIDENCE_READY"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    ORDER_FIELDS_FORBIDDEN = "ORDER_FIELDS_FORBIDDEN"


class SizingConstraint(BaseModel):
    """Portfolio-level constraints for target-weight evidence only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    portfolio_value_krw: Decimal = Field(default=Decimal("100000000"), gt=0)
    max_position_weight: Decimal = Field(default=Decimal("0.15"), gt=0, le=1)
    min_cash_weight: Decimal = Field(default=Decimal("0.10"), ge=0, le=1)
    risk_on_gross_exposure: Decimal = Field(default=Decimal("0.90"), ge=0, le=1)
    neutral_gross_exposure: Decimal = Field(default=Decimal("0.70"), ge=0, le=1)
    risk_off_gross_exposure: Decimal = Field(default=Decimal("0.30"), ge=0, le=1)
    crisis_gross_exposure: Decimal = Field(default=Decimal("0.00"), ge=0, le=1)
    liquidity_cap_pct_of_trading_value: Decimal = Field(
        default=Decimal("0.01"),
        ge=0,
        le=1,
    )
    max_sector_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    max_theme_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)

    @model_validator(mode="after")
    def validate_cash_and_gross_caps(self) -> "SizingConstraint":
        max_allowed_gross = Decimal("1") - self.min_cash_weight
        caps = {
            MarketRegime.RISK_ON: self.risk_on_gross_exposure,
            MarketRegime.NEUTRAL: self.neutral_gross_exposure,
            MarketRegime.RISK_OFF: self.risk_off_gross_exposure,
            MarketRegime.CRISIS: self.crisis_gross_exposure,
        }
        for regime, cap in caps.items():
            if cap > max_allowed_gross:
                raise ValueError(
                    f"{regime.value} gross exposure exceeds min cash buffer"
                )
        return self

    def gross_cap_for(self, regime: MarketRegime) -> Decimal:
        if regime is MarketRegime.RISK_ON:
            return self.risk_on_gross_exposure
        if regime is MarketRegime.NEUTRAL:
            return self.neutral_gross_exposure
        if regime is MarketRegime.RISK_OFF:
            return self.risk_off_gross_exposure
        return self.crisis_gross_exposure


class StrategyPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    strategy_id: str = Field(min_length=1, max_length=100)
    max_candidates: int = Field(default=20, ge=1, le=100)
    constraints: SizingConstraint = Field(default_factory=SizingConstraint)
    allow_zero_weight_proposals: bool = True

    @field_validator("strategy_id")
    @classmethod
    def normalize_strategy_id(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("strategy_id is required")
        return value


class TargetWeightLineage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_packet_id: str = Field(min_length=1, max_length=120)
    candidate_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_snapshot_id: str = Field(min_length=1, max_length=100)
    factor_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    target_output_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )


class TargetWeightProposal(BaseModel):
    """A target-weight proposal; never an executable order."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    strategy_id: str = Field(min_length=1, max_length=100)
    rank: int = Field(ge=1)
    composite_score: Decimal = Field(ge=0, le=1)
    target_weight: Decimal = Field(ge=0, le=1)
    maximum_target_weight: Decimal = Field(ge=0, le=1)
    sector: str = Field(min_length=1, max_length=100)
    theme: str = Field(min_length=1, max_length=100)
    allocation_reason_codes: list[AllocationReasonCode] = Field(min_length=1)
    source_reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    evidence: dict[str, Any] = Field(default_factory=dict)
    lineage: TargetWeightLineage

    @field_validator("allocation_reason_codes")
    @classmethod
    def unique_allocation_reason_codes(
        cls,
        value: list[AllocationReasonCode],
    ) -> list[AllocationReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @field_validator("source_reason_codes", "risk_notes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_target_range(self) -> "TargetWeightProposal":
        if self.target_weight > self.maximum_target_weight:
            raise ValueError("target_weight cannot exceed maximum_target_weight")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_target_weight_safe(self.model_dump(mode="json"))


class TargetWeightDecisionEvidence(BaseModel):
    """Qwen/AI-Validator-readable target-weight evidence, not an order."""

    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(min_length=1, max_length=160)
    snapshot_id: str = Field(min_length=1, max_length=120)
    purpose: Literal["TARGET_WEIGHT_EVIDENCE"] = "TARGET_WEIGHT_EVIDENCE"
    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)
    suggested_target_weight: Decimal = Field(ge=0, le=1)
    maximum_target_weight: Decimal = Field(ge=0, le=1)
    allowed_reason_codes: list[str] = Field(min_length=1, max_length=10)
    allocation_reason_codes: list[AllocationReasonCode] = Field(min_length=1)
    output_contract: dict[str, Any]
    instructions: list[str] = Field(min_length=1)
    lineage: TargetWeightLineage

    def model_post_init(self, __context: Any) -> None:
        assert_target_weight_safe(self.model_dump(mode="json"))


class PortfolioTargetManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = TARGET_WEIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: PortfolioTargetStatus
    candidate_packet_id: str = Field(min_length=1, max_length=120)
    candidate_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    proposal_count: int = Field(ge=0)
    target_weight_sum: Decimal = Field(ge=0, le=1)
    cash_weight: Decimal = Field(ge=0, le=1)
    market_regime: MarketRegime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_counts: dict[str, int]
    constraints: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Portfolio target manifest created_at must be timezone-aware")
        return value


class PortfolioTargetSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = TARGET_WEIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: PortfolioTargetStatus
    market_regime: MarketRegime
    proposals: list[TargetWeightProposal]
    decision_evidence: list[TargetWeightDecisionEvidence]
    target_weight_sum: Decimal = Field(ge=0, le=1)
    cash_weight: Decimal = Field(ge=0, le=1)
    constraints: SizingConstraint
    lineage: TargetWeightLineage
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: PortfolioTargetManifest

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Portfolio target snapshot created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_snapshot(self) -> "PortfolioTargetSnapshot":
        if self.status is PortfolioTargetStatus.PASS:
            if self.errors:
                raise ValueError("PASS portfolio target snapshot cannot contain errors")
            if not self.proposals:
                raise ValueError("PASS portfolio target snapshot must include proposals")
            if len(self.proposals) != len(self.decision_evidence):
                raise ValueError("Decision evidence count must match proposals")
        if self.market_regime is MarketRegime.CRISIS and self.proposals:
            raise ValueError("CRISIS regime cannot include target proposals")
        if self.target_weight_sum + self.cash_weight > Decimal("1.0001"):
            raise ValueError("Target weights and cash weight exceed 100%")
        if self.cash_weight < self.constraints.min_cash_weight:
            raise ValueError("Cash weight is below minimum cash buffer")
        if self.target_weight_sum > self.constraints.gross_cap_for(self.market_regime):
            raise ValueError("Target weight sum exceeds regime gross exposure cap")
        if self.lineage.target_output_fingerprint != self.output_fingerprint:
            raise ValueError("Target lineage output fingerprint mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Manifest output fingerprint mismatch")
        if self.manifest.proposal_count != len(self.proposals):
            raise ValueError("Manifest proposal count mismatch")
        if self.manifest.target_weight_sum != self.target_weight_sum:
            raise ValueError("Manifest target weight sum mismatch")
        if self.manifest.cash_weight != self.cash_weight:
            raise ValueError("Manifest cash weight mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_target_weight_safe(self.model_dump(mode="json"))


FORBIDDEN_ORDER_KEY_RE = re.compile(
    r"(?:^qty$|^quantity$|order[_-]?(?:qty|quantity|price)|"
    r"broker[_-]?order[_-]?id|order[_-]?id)",
    re.IGNORECASE,
)


def assert_target_weight_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw payloads, and executable order fields."""
    assert_safe_evidence(value)
    _assert_no_order_fields(value, path=path)


def _assert_no_order_fields(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if FORBIDDEN_ORDER_KEY_RE.search(key_text):
                raise ValueError(f"Order field is forbidden at {path}.{key_text}")
            _assert_no_order_fields(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_order_fields(item, path=f"{path}[{index}]")
