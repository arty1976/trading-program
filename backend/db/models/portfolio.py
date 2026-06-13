from sqlalchemy import String, Integer, Float, DateTime, Date, Numeric
from sqlalchemy.orm import Mapped, mapped_column
from datetime import datetime, date
from zoneinfo import ZoneInfo
from backend.db.base import Base

def _now_kst() -> datetime:
    return datetime.now(ZoneInfo("Asia/Seoul"))

class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(10), unique=True, nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    avg_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False, default=0.0)
    current_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=True)
    unrealized_pnl: Mapped[float] = mapped_column(Numeric(15, 2), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst)
    last_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst, onupdate=_now_kst)

class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    total_assets: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    cash_balance: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    stock_value: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    cash_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst)
