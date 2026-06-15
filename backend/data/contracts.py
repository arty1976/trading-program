from datetime import datetime, date
from decimal import Decimal
from typing import List, Dict, Any, Literal
from pydantic import BaseModel, Field, model_validator, field_validator
import re

class BaseSnapshot(BaseModel):
    """
    Base data snapshot schema with KST checks and lineage parameters.
    """
    source: str
    as_of: datetime
    fetched_at: datetime
    snapshot_id: str

    @field_validator("as_of", "fetched_at")
    @classmethod
    def validate_kst_timezone(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("Datetime must be timezone-aware.")
        offset = v.tzinfo.utcoffset(v)
        if offset is None or offset.total_seconds() != 9 * 3600:
            raise ValueError("Timezone must be KST (Asia/Seoul, UTC+09:00).")
        return v

    @field_validator("snapshot_id")
    @classmethod
    def validate_snapshot_id(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("snapshot_id must be a non-empty, non-whitespace string.")
        if v != v.strip():
            raise ValueError("snapshot_id must not contain leading or trailing whitespaces.")
        return v

    @model_validator(mode="after")
    def validate_datetime_order(self) -> "BaseSnapshot":
        if self.fetched_at < self.as_of:
            raise ValueError("fetched_at must be greater than or equal to as_of.")
        return self


class SymbolSnapshot(BaseSnapshot):
    """
    Snapshot class requiring a valid 6-digit stock code.
    """
    symbol: str

    @field_validator("symbol")
    @classmethod
    def validate_symbol_code(cls, v: str) -> str:
        if not re.match(r"^\d{6}$", v):
            raise ValueError(f"symbol must be a 6-digit stock code, got '{v}'")
        return v


class EodPriceSnapshot(SymbolSnapshot):
    """
    End of day price data contract.
    """
    source: Literal["krx", "kis"]
    trade_date: date
    open_price: Decimal
    high_price: Decimal
    low_price: Decimal
    close_price: Decimal
    volume: int

    @field_validator("source", mode="before")
    @classmethod
    def validate_source(cls, v: Any) -> Any:
        if v not in ("krx", "kis"):
            raise ValueError(f"EodPriceSnapshot source must be 'krx' or 'kis', got '{v}'")
        return v

    @model_validator(mode="after")
    def validate_ohlcv(self) -> "EodPriceSnapshot":
        if self.open_price <= 0 or self.high_price <= 0 or self.low_price <= 0 or self.close_price <= 0:
            raise ValueError("All prices must be strictly greater than 0.")
        if self.volume < 0:
            raise ValueError("Volume cannot be negative.")
        if self.high_price < self.low_price:
            raise ValueError("High price cannot be less than low price.")
        if self.high_price < self.open_price or self.high_price < self.close_price:
            raise ValueError("High price must be greater than or equal to open and close prices.")
        if self.low_price > self.open_price or self.low_price > self.close_price:
            raise ValueError("Low price must be less than or equal to open and close prices.")
        return self


class RealtimeQuote(SymbolSnapshot):
    """
    Real-time quote data contract.
    """
    source: Literal["kis"]
    bid_price: Decimal
    ask_price: Decimal
    price: Decimal
    volume: int

    @field_validator("source", mode="before")
    @classmethod
    def validate_source(cls, v: Any) -> Any:
        if v != "kis":
            raise ValueError(f"RealtimeQuote source must be 'kis', got '{v}'")
        return v

    @model_validator(mode="after")
    def validate_quote_integrity(self) -> "RealtimeQuote":
        if self.bid_price < 0 or self.ask_price < 0 or self.price < 0:
            raise ValueError("Prices cannot be negative.")
        if self.volume < 0:
            raise ValueError("Volume cannot be negative.")
        return self


class DisclosureBatch(BaseSnapshot):
    """
    Disclosure feed collection contract.
    """
    source: Literal["dart"]
    disclosures: List[Dict[str, Any]]

    @field_validator("source", mode="before")
    @classmethod
    def validate_source(cls, v: Any) -> Any:
        if v != "dart":
            raise ValueError(f"DisclosureBatch source must be 'dart', got '{v}'")
        return v


class FinancialSnapshot(SymbolSnapshot):
    """
    Company financial accounts snapshot contract.
    """
    source: Literal["dart", "kis"]
    report_id: str
    period: str
    published_at: datetime
    version: str

    total_assets: Decimal
    total_liabilities: Decimal
    equity: Decimal
    revenue: Decimal
    operating_income: Decimal
    net_income: Decimal
    operating_cash_flow: Decimal
    current_assets: Decimal
    current_liabilities: Decimal
    outstanding_shares: int

    @field_validator("source", mode="before")
    @classmethod
    def validate_source(cls, v: Any) -> Any:
        if v not in ("dart", "kis"):
            raise ValueError(f"FinancialSnapshot source must be 'dart' or 'kis', got '{v}'")
        return v

    @field_validator("published_at")
    @classmethod
    def validate_published_at_kst(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("published_at must be timezone-aware.")
        offset = v.tzinfo.utcoffset(v)
        if offset is None or offset.total_seconds() != 9 * 3600:
            raise ValueError("published_at timezone must be KST (UTC+09:00).")
        return v
