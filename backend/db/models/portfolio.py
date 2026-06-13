from sqlalchemy import String, Integer, DateTime, Float, Numeric
from sqlalchemy.orm import Mapped, mapped_column
from backend.db.base import Base, _now_kst
from datetime import datetime


class Position(Base):
    __tablename__ = "positions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    symbol: Mapped[str] = mapped_column(String(10), unique=True, nullable=False, index=True)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    avg_price: Mapped[float] = mapped_column(Numeric(10, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst)
    last_updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst, onupdate=_now_kst)


class PortfolioSnapshot(Base):
    __tablename__ = "portfolio_snapshots"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    snapshot_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    total_assets: Mapped[float] = mapped_column(Numeric(15, 2), nullable=False)
    cash_ratio: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now_kst)
