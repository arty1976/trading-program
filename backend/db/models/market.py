from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import (
    JSON,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


def _now_kst() -> datetime:
    return datetime.now(ZoneInfo("Asia/Seoul"))


class CollectionManifest(Base):
    __tablename__ = "collection_manifests"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "target_date",
            "snapshot_id",
            name="uq_collection_manifests_source_target_snapshot",
        ),
        Index("ix_collection_manifests_status_target_date", "status", "target_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    target_date: Mapped[date] = mapped_column(Date, nullable=False)
    snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checksum: Mapped[str | None] = mapped_column(String(128))
    error_message: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class MarketRawData(Base):
    __tablename__ = "market_raw_data"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "trade_date", "source", name="uq_market_raw_data_natural_key"
        ),
        Index("ix_market_raw_data_source_trade_date", "source", "trade_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    manifest_id: Mapped[int] = mapped_column(
        ForeignKey("collection_manifests.id", ondelete="RESTRICT"), nullable=False
    )
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class MarketDailyPrice(Base):
    __tablename__ = "market_daily_prices"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "trade_date", name="uq_market_daily_prices_symbol_trade_date"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    open_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    high_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    low_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    close_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    volume: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class CorporateAction(Base):
    __tablename__ = "corporate_actions"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "event_type",
            "effective_at",
            "version",
            name="uq_corporate_actions_natural_key",
        ),
        Index("ix_corporate_actions_symbol_known_at", "symbol", "known_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    effective_at: Mapped[date] = mapped_column(Date, nullable=False)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    adjustment_factor: Mapped[Decimal] = mapped_column(
        Numeric(20, 10), nullable=False, default=Decimal("1")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class CorporateDisclosure(Base):
    __tablename__ = "corporate_disclosures"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "announcement_id",
            "version",
            name="uq_corporate_disclosures_natural_key",
        ),
        Index("ix_corporate_disclosures_symbol_known_at", "symbol", "known_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    announcement_id: Mapped[str] = mapped_column(String(100), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    disclosure_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    announcement_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class DisclosureCorrection(Base):
    __tablename__ = "disclosure_corrections"
    __table_args__ = (
        UniqueConstraint(
            "original_disclosure_id",
            "corrected_disclosure_id",
            name="uq_disclosure_corrections_pair",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    original_disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("corporate_disclosures.id", ondelete="RESTRICT"), nullable=False
    )
    corrected_disclosure_id: Mapped[int] = mapped_column(
        ForeignKey("corporate_disclosures.id", ondelete="RESTRICT"), nullable=False
    )
    corrected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class FinancialReport(Base):
    __tablename__ = "financial_reports"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "year",
            "quarter",
            "report_type",
            "version",
            name="uq_financial_reports_natural_key",
        ),
        Index("ix_financial_reports_symbol_known_at", "symbol", "known_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    quarter: Mapped[int] = mapped_column(Integer, nullable=False)
    report_type: Mapped[str] = mapped_column(String(40), nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class FinancialFact(Base):
    __tablename__ = "financial_facts"
    __table_args__ = (
        UniqueConstraint(
            "report_id",
            "account_name",
            "period_end",
            name="uq_financial_facts_report_account_period",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("financial_reports.id", ondelete="CASCADE"), nullable=False, index=True
    )
    account_name: Mapped[str] = mapped_column(String(200), nullable=False)
    amount: Mapped[Decimal | None] = mapped_column(Numeric(24, 4))
    unit: Mapped[str | None] = mapped_column(String(32))
    period_start: Mapped[date | None] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class StockStatusEvent(Base):
    __tablename__ = "stock_status_events"
    __table_args__ = (
        UniqueConstraint(
            "symbol",
            "event_type",
            "start_date",
            "known_at",
            name="uq_stock_status_events_natural_key",
        ),
        Index("ix_stock_status_events_symbol_dates", "symbol", "start_date", "end_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[date | None] = mapped_column(Date)
    known_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class ListedStockHistory(Base):
    __tablename__ = "listed_stock_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    company_name: Mapped[str] = mapped_column(String(100), nullable=False)
    market_type: Mapped[str] = mapped_column(String(20), nullable=False)
    listing_date: Mapped[date] = mapped_column(Date, nullable=False)
    delisting_date: Mapped[date | None] = mapped_column(Date)
    is_suspended: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class FactorSnapshot(Base):
    __tablename__ = "factor_snapshots"
    __table_args__ = (
        UniqueConstraint("snapshot_id", name="uq_factor_snapshots_snapshot_id"),
        Index("ix_factor_snapshots_trade_strategy", "trade_date", "strategy_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    lineage: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class StockFactor(Base):
    __tablename__ = "stock_factors"
    __table_args__ = (
        UniqueConstraint("snapshot_id", "symbol", name="uq_stock_factors_snapshot_symbol"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_id: Mapped[str | None] = mapped_column(
        ForeignKey("factor_snapshots.snapshot_id", ondelete="CASCADE"), index=True
    )
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    calc_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    momentum_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    value_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    quality_score: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class ActiveFactorSnapshot(Base):
    __tablename__ = "active_factor_snapshot"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    strategy_version: Mapped[str] = mapped_column(String(64), primary_key=True)
    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("factor_snapshots.snapshot_id", ondelete="RESTRICT"), nullable=False
    )
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StockFuturesDaily(Base):
    __tablename__ = "stock_futures_daily"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "trade_date", name="uq_stock_futures_daily_symbol_trade_date"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    close_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    open_interest: Mapped[int] = mapped_column(Integer, nullable=False)
    volume: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class IndexFuturesDaily(Base):
    __tablename__ = "index_futures_daily"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "trade_date", name="uq_index_futures_daily_symbol_trade_date"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    close_price: Mapped[Decimal] = mapped_column(Numeric(15, 4), nullable=False)
    open_interest: Mapped[int] = mapped_column(Integer, nullable=False)
    volume: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class MarketRegimeSnapshot(Base):
    __tablename__ = "market_regime_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "regime_date",
            "strategy_version",
            "snapshot_id",
            name="uq_market_regime_snapshots_natural_key",
        ),
        Index("ix_market_regime_snapshots_date_strategy", "regime_date", "strategy_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    regime_date: Mapped[date] = mapped_column(Date, nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    calculated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    lineage: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )


class MarketRegime(Base):
    __tablename__ = "market_regime"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    regime_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_now_kst
    )

    def __init__(self, **kwargs: Any):
        if "date" in kwargs:
            kwargs["regime_date"] = kwargs.pop("date")
        if "regime" in kwargs:
            kwargs["state"] = kwargs.pop("regime")
        super().__init__(**kwargs)

    @property
    def date(self) -> date:
        return self.regime_date

    @date.setter
    def date(self, value: date) -> None:
        self.regime_date = value

    @property
    def regime(self) -> str:
        return self.state

    @regime.setter
    def regime(self, value: str) -> None:
        self.state = value
