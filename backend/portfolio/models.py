"""P5G read-only portfolio state schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.ai.candidate_evidence_models import assert_safe_evidence


PORTFOLIO_STATE_SCHEMA_VERSION = "p5g.v1"


class PortfolioStateStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class PortfolioStateReasonCode(StrEnum):
    PORTFOLIO_STATE_PASS = "PORTFOLIO_STATE_PASS"
    STATE_INPUT_MISSING = "STATE_INPUT_MISSING"
    STATE_INPUT_STALE = "STATE_INPUT_STALE"
    STATE_NETWORK_FORBIDDEN = "STATE_NETWORK_FORBIDDEN"
    CASH_NEGATIVE = "CASH_NEGATIVE"
    CASH_INSUFFICIENT = "CASH_INSUFFICIENT"
    POSITION_INVALID = "POSITION_INVALID"
    PENDING_CONFLICT = "PENDING_CONFLICT"
    DAILY_USAGE_EXCEEDED = "DAILY_USAGE_EXCEEDED"
    EXPOSURE_LIMIT_EXCEEDED = "EXPOSURE_LIMIT_EXCEEDED"
    TARGET_SNAPSHOT_NOT_PASS = "TARGET_SNAPSHOT_NOT_PASS"
    AI_BRIDGE_NOT_PASS = "AI_BRIDGE_NOT_PASS"
    TARGET_CONFLICTS_PORTFOLIO = "TARGET_CONFLICTS_PORTFOLIO"
    LINEAGE_MISMATCH = "LINEAGE_MISMATCH"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    EXECUTABLE_FIELD_FORBIDDEN = "EXECUTABLE_FIELD_FORBIDDEN"


class PendingOrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    REDUCE = "REDUCE"
    EXIT = "EXIT"


class PortfolioStatePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_state_age_minutes: int = Field(default=30, ge=1)
    min_cash_weight: Decimal = Field(default=Decimal("0.10"), ge=0, le=1)
    max_position_weight: Decimal = Field(default=Decimal("0.15"), gt=0, le=1)
    max_sector_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    max_theme_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    max_pending_per_symbol: int = Field(default=1, ge=0)
    max_daily_order_count: int = Field(default=10, ge=0)
    max_daily_gross_buy_weight: Decimal = Field(default=Decimal("0.50"), ge=0, le=1)
    max_daily_notional_krw: Decimal = Field(default=Decimal("20000000"), ge=0)
    allow_network_calls: bool = False


class CashSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["KRW"] = "KRW"
    available_cash_krw: Decimal = Field(ge=0)
    settled_cash_krw: Decimal = Field(ge=0)
    total_cash_krw: Decimal = Field(ge=0)
    total_equity_krw: Decimal = Field(gt=0)
    cash_weight: Decimal = Field(ge=0, le=1)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def validate_updated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Cash updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_cash_contract(self) -> "CashSnapshot":
        if self.available_cash_krw > self.total_cash_krw:
            raise ValueError("available_cash_krw cannot exceed total_cash_krw")
        if self.total_cash_krw > self.total_equity_krw:
            raise ValueError("total_cash_krw cannot exceed total_equity_krw")
        return self


class PositionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    held_shares: int = Field(ge=0)
    market_value_krw: Decimal = Field(ge=0)
    current_weight: Decimal = Field(ge=0, le=1)
    sector: str = Field(min_length=1, max_length=100)
    theme: str = Field(min_length=1, max_length=100)
    updated_at: datetime

    @field_validator("sector", "theme")
    @classmethod
    def normalize_bucket(cls, value: str) -> str:
        return value.strip().upper() or "UNCLASSIFIED"

    @field_validator("updated_at")
    @classmethod
    def validate_updated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Position updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_position_contract(self) -> "PositionSnapshot":
        if self.held_shares == 0 and (self.market_value_krw > 0 or self.current_weight > 0):
            raise ValueError("zero held_shares cannot carry market value or weight")
        if self.held_shares > 0 and self.market_value_krw <= 0:
            raise ValueError("positive held_shares require market_value_krw")
        return self


class PendingOrderSnapshot(BaseModel):
    """Read-only pending intent snapshot; not an executable broker order."""

    model_config = ConfigDict(extra="forbid")

    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: PendingOrderSide
    remaining_shares: int = Field(gt=0)
    target_weight_delta: Decimal = Field(default=Decimal("0"), ge=-1, le=1)
    status: Literal["PENDING", "PARTIAL"] = "PENDING"
    created_at: datetime
    valid_until: datetime | None = None

    @field_validator("created_at", "valid_until")
    @classmethod
    def validate_datetimes(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Pending snapshot datetimes must be timezone-aware")
        return value


class ExposureSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    gross_exposure: Decimal = Field(ge=0, le=1)
    cash_weight: Decimal = Field(ge=0, le=1)
    sector_weights: dict[str, Decimal] = Field(default_factory=dict)
    theme_weights: dict[str, Decimal] = Field(default_factory=dict)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def validate_updated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Exposure updated_at must be timezone-aware")
        return value

    @field_validator("sector_weights", "theme_weights")
    @classmethod
    def validate_weight_map(cls, value: dict[str, Decimal]) -> dict[str, Decimal]:
        normalized: dict[str, Decimal] = {}
        for key, weight in value.items():
            bucket = key.strip().upper() or "UNCLASSIFIED"
            if weight < 0 or weight > 1:
                raise ValueError("Exposure weights must be between 0 and 1")
            normalized[bucket] = weight
        return dict(sorted(normalized.items()))


class DailyUsageSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    as_of_date: date
    used_order_count: int = Field(ge=0)
    max_order_count: int = Field(ge=0)
    used_gross_buy_weight: Decimal = Field(ge=0, le=1)
    max_gross_buy_weight: Decimal = Field(ge=0, le=1)
    used_notional_krw: Decimal = Field(ge=0)
    max_notional_krw: Decimal = Field(ge=0)

    @model_validator(mode="after")
    def validate_usage_contract(self) -> "DailyUsageSnapshot":
        if self.used_order_count > self.max_order_count:
            raise ValueError("used_order_count exceeds max_order_count")
        if self.used_gross_buy_weight > self.max_gross_buy_weight:
            raise ValueError("used_gross_buy_weight exceeds max_gross_buy_weight")
        if self.used_notional_krw > self.max_notional_krw:
            raise ValueError("used_notional_krw exceeds max_notional_krw")
        return self


class PortfolioStateManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = PORTFOLIO_STATE_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    status: PortfolioStateStatus
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    position_count: int = Field(ge=0)
    pending_order_count: int = Field(ge=0)
    reason_counts: dict[str, int]
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Portfolio state manifest created_at must be timezone-aware")
        return value


class PortfolioStateSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = PORTFOLIO_STATE_SCHEMA_VERSION
    as_of_date: date
    state_timestamp: datetime
    created_at: datetime
    status: PortfolioStateStatus
    cash: CashSnapshot
    positions: list[PositionSnapshot]
    pending_orders: list[PendingOrderSnapshot] = Field(default_factory=list)
    exposures: ExposureSnapshot
    daily_usage: DailyUsageSnapshot
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: PortfolioStateManifest

    @field_validator("state_timestamp", "created_at")
    @classmethod
    def validate_timestamps(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Portfolio state timestamps must be timezone-aware")
        return value

    @property
    def position_by_symbol(self) -> dict[str, PositionSnapshot]:
        return {position.symbol: position for position in self.positions}

    @property
    def pending_symbols(self) -> set[str]:
        return {pending.symbol for pending in self.pending_orders}

    @model_validator(mode="after")
    def validate_snapshot(self) -> "PortfolioStateSnapshot":
        if self.status is PortfolioStateStatus.PASS:
            if self.errors:
                raise ValueError("PASS portfolio state cannot contain errors")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Portfolio state manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Portfolio state manifest output fingerprint mismatch")
        if self.manifest.position_count != len(self.positions):
            raise ValueError("Portfolio state manifest position count mismatch")
        if self.manifest.pending_order_count != len(self.pending_orders):
            raise ValueError("Portfolio state manifest pending count mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


FORBIDDEN_PORTFOLIO_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|order[_-]?(?:qty|quantity|price)|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"account[_-]?no|hashkey|tr[_-]?id)",
    re.IGNORECASE,
)
FORBIDDEN_PORTFOLIO_RAW_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:portfolio|kis|broker|response|payload|data)|"
    r"(?:portfolio|kis|broker)[_-]?raw|raw[_-]?response)",
    re.IGNORECASE,
)


def assert_portfolio_state_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw broker/account payloads, and executable order fields."""
    _assert_no_forbidden_portfolio_keys(value, path=path)
    try:
        assert_safe_evidence(value)
    except ValueError as exc:
        message = str(exc)
        if "Raw data field" in message:
            raise ValueError(f"Raw portfolio field is forbidden: {message}") from exc
        raise


def _assert_no_forbidden_portfolio_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if FORBIDDEN_PORTFOLIO_RAW_KEY_RE.search(key_text):
                raise ValueError(f"Raw portfolio field is forbidden at {path}.{key_text}")
            if FORBIDDEN_PORTFOLIO_KEY_RE.search(key_text):
                raise ValueError(f"Executable order field is forbidden at {path}.{key_text}")
            _assert_no_forbidden_portfolio_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_forbidden_portfolio_keys(item, path=f"{path}[{index}]")
