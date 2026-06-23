"""P5B investable-universe schemas and standardized exclusion reasons."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


UNIVERSE_SCHEMA_VERSION = "p5b.v1"


class UniverseQualityStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class UniverseReasonCode(StrEnum):
    COLLECTOR_RESULT_UNUSABLE = "COLLECTOR_RESULT_UNUSABLE"
    LISTING_INACTIVE = "LISTING_INACTIVE"
    DELISTED = "DELISTED"
    TRADING_SUSPENDED = "TRADING_SUSPENDED"
    MANAGEMENT_ISSUE = "MANAGEMENT_ISSUE"
    DAILY_PRICE_MISSING = "DAILY_PRICE_MISSING"
    REQUIRED_PRICE_FIELDS_MISSING = "REQUIRED_PRICE_FIELDS_MISSING"
    PRICE_DATA_STALE = "PRICE_DATA_STALE"
    TRADING_VALUE_MISSING = "TRADING_VALUE_MISSING"
    TRADING_VALUE_BELOW_MINIMUM = "TRADING_VALUE_BELOW_MINIMUM"
    DISCLOSURE_RISK_BLOCKED = "DISCLOSURE_RISK_BLOCKED"
    FINANCIAL_DATA_MISSING = "FINANCIAL_DATA_MISSING"
    FINANCIAL_DATA_INCOMPLETE = "FINANCIAL_DATA_INCOMPLETE"
    DUPLICATE_SYMBOL_DATA = "DUPLICATE_SYMBOL_DATA"


REASON_DESCRIPTIONS: dict[UniverseReasonCode, str] = {
    UniverseReasonCode.COLLECTOR_RESULT_UNUSABLE: "Required collector result is not usable",
    UniverseReasonCode.LISTING_INACTIVE: "Listed-stock record is inactive",
    UniverseReasonCode.DELISTED: "Stock is delisted as of the snapshot date",
    UniverseReasonCode.TRADING_SUSPENDED: "Stock is trading-suspended",
    UniverseReasonCode.MANAGEMENT_ISSUE: "Stock is designated as a management issue",
    UniverseReasonCode.DAILY_PRICE_MISSING: "Required daily price is missing",
    UniverseReasonCode.REQUIRED_PRICE_FIELDS_MISSING: "Required OHLCV field is missing",
    UniverseReasonCode.PRICE_DATA_STALE: "Daily price does not match the snapshot date",
    UniverseReasonCode.TRADING_VALUE_MISSING: "Required trading value is missing",
    UniverseReasonCode.TRADING_VALUE_BELOW_MINIMUM: "Trading value is below policy minimum",
    UniverseReasonCode.DISCLOSURE_RISK_BLOCKED: "Blocking disclosure risk tag is present",
    UniverseReasonCode.FINANCIAL_DATA_MISSING: "Financial statement record is missing",
    UniverseReasonCode.FINANCIAL_DATA_INCOMPLETE: "Required financial fields are incomplete",
    UniverseReasonCode.DUPLICATE_SYMBOL_DATA: "Collector supplied duplicate symbol records",
}


class UniversePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    minimum_trading_value: Decimal = Field(default=Decimal("1000000000"), ge=0)
    require_financials: bool = True
    required_financial_fields: tuple[str, ...] = (
        "assets",
        "liabilities",
        "equity",
    )
    blocked_risk_tags: frozenset[str] = frozenset(
        {
            "BANKRUPTCY",
            "DELISTING_RISK",
            "RESTRUCTURING",
            "CAPITAL_REDUCTION",
            "DISCLOSURE_VIOLATION",
        }
    )


class UniverseMember(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    market: str = Field(min_length=1, max_length=20)
    included: bool
    quality_status: UniverseQualityStatus
    reason_codes: list[UniverseReasonCode] = Field(default_factory=list)
    exclusion_reasons: list[str] = Field(default_factory=list)
    trade_date: date | None = None
    close_price: Decimal | None = Field(default=None, gt=0)
    trading_value: Decimal | None = Field(default=None, ge=0)
    risk_tags: list[str] = Field(default_factory=list)
    financial_complete: bool = False

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[UniverseReasonCode],
    ) -> list[UniverseReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @field_validator("risk_tags")
    @classmethod
    def unique_risk_tags(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_membership(self) -> "UniverseMember":
        if self.included:
            if self.quality_status is not UniverseQualityStatus.PASS:
                raise ValueError("Included universe member must have PASS quality")
            if self.reason_codes or self.exclusion_reasons:
                raise ValueError("Included universe member cannot have exclusion reasons")
        elif not self.reason_codes:
            raise ValueError("Excluded universe member must have a reason code")
        return self


class UniverseBuildManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=100)
    schema_version: str = UNIVERSE_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    status: UniverseQualityStatus
    input_fingerprints: dict[str, str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    total_count: int = Field(ge=0)
    included_count: int = Field(ge=0)
    excluded_count: int = Field(ge=0)
    reason_counts: dict[str, int]
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Universe manifest created_at must be timezone-aware")
        return value


class UniverseSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=100)
    schema_version: str = UNIVERSE_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    quality_status: UniverseQualityStatus
    members: list[UniverseMember]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: UniverseBuildManifest

    @property
    def included_symbols(self) -> list[str]:
        return [member.symbol for member in self.members if member.included]

    @property
    def excluded_symbols(self) -> list[str]:
        return [member.symbol for member in self.members if not member.included]

    @model_validator(mode="after")
    def validate_snapshot(self) -> "UniverseSnapshot":
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("Universe snapshot created_at must be timezone-aware")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Universe manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Universe manifest output fingerprint mismatch")
        if self.manifest.total_count != len(self.members):
            raise ValueError("Universe manifest total_count mismatch")
        if self.manifest.included_count != len(self.included_symbols):
            raise ValueError("Universe manifest included_count mismatch")
        if self.quality_status is UniverseQualityStatus.PASS and not self.included_symbols:
            raise ValueError("PASS universe must include at least one symbol")
        return self
