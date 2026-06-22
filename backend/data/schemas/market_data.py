"""Strict normalized records accepted from P5A collector adapters."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


KST = ZoneInfo("Asia/Seoul")
QualityStatus = Literal["PASS", "WARN", "FAIL"]
_SYMBOL_RE = re.compile(r"^\d{6}$")


class NormalizedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source: str = Field(min_length=1, max_length=50)
    collected_at: datetime
    quality_status: QualityStatus = "PASS"

    @field_validator("collected_at")
    @classmethod
    def normalize_collected_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("collected_at must be timezone-aware")
        return value.astimezone(KST)


class SymbolRecord(NormalizedRecord):
    symbol: str

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_symbol(cls, value: object) -> str:
        text = str(value).strip()
        if text.isdigit() and 1 <= len(text) <= 6:
            text = text.zfill(6)
        if not _SYMBOL_RE.fullmatch(text):
            raise ValueError("symbol must be a 6-digit Korean stock code")
        return text


class ListedStockRecord(SymbolRecord):
    name: str = Field(min_length=1, max_length=200)
    market: Literal["KOSPI", "KOSDAQ", "KONEX"]
    listing_date: date
    delisting_date: date | None = None
    is_active: bool
    is_trading_suspended: bool | None = None
    is_management_issue: bool | None = None

    @model_validator(mode="after")
    def validate_listing_lifecycle(self) -> "ListedStockRecord":
        if self.delisting_date is not None and self.delisting_date < self.listing_date:
            raise ValueError("delisting_date cannot precede listing_date")
        if self.is_active and self.delisting_date is not None:
            raise ValueError("active stock cannot have a delisting_date")
        return self


class DailyPriceRecord(SymbolRecord):
    trade_date: date
    open_price: Decimal = Field(gt=0)
    high_price: Decimal = Field(gt=0)
    low_price: Decimal = Field(gt=0)
    close_price: Decimal = Field(gt=0)
    volume: int = Field(ge=0)
    trading_value: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_ohlc(self) -> "DailyPriceRecord":
        if self.high_price < max(
            self.open_price,
            self.close_price,
            self.low_price,
        ):
            raise ValueError("high_price must be the highest OHLC value")
        if self.low_price > min(
            self.open_price,
            self.close_price,
            self.high_price,
        ):
            raise ValueError("low_price must be the lowest OHLC value")
        return self


class CorporateActionRecord(SymbolRecord):
    action_type: str = Field(min_length=1, max_length=50)
    effective_date: date
    ratio: Decimal | None = Field(default=None, gt=0)
    amount: Decimal | None = Field(default=None, ge=0)


class DartDisclosureRecord(NormalizedRecord):
    symbol: str | None = None
    corp_code: str | None = Field(default=None, pattern=r"^\d{8}$")
    receipt_no: str = Field(min_length=1, max_length=30)
    report_name: str = Field(min_length=1, max_length=500)
    disclosure_date: date
    disclosure_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?$")
    risk_tags: list[str] = Field(default_factory=list)

    @field_validator("symbol", mode="before")
    @classmethod
    def normalize_optional_symbol(cls, value: object) -> str | None:
        if value is None or str(value).strip() == "":
            return None
        return SymbolRecord.normalize_symbol(value)

    @field_validator("risk_tags")
    @classmethod
    def normalize_risk_tags(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if any(len(item) > 100 for item in normalized):
            raise ValueError("risk tag is too long")
        return normalized


class FinancialStatementRecord(SymbolRecord):
    corp_code: str | None = Field(default=None, pattern=r"^\d{8}$")
    fiscal_year: int = Field(ge=1900, le=2200)
    fiscal_quarter: int | None = Field(default=None, ge=1, le=4)
    report_date: date | None = None
    revenue: Decimal | None = None
    operating_income: Decimal | None = None
    net_income: Decimal | None = None
    equity: Decimal | None = None
    assets: Decimal | None = Field(default=None, ge=0)
    liabilities: Decimal | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_balance_sheet(self) -> "FinancialStatementRecord":
        if self.assets is not None and self.liabilities is not None:
            if self.liabilities > self.assets and (self.equity or Decimal("0")) >= 0:
                raise ValueError(
                    "liabilities cannot exceed assets when equity is non-negative"
                )
        return self
