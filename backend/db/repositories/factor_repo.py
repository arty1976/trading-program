from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from math import isfinite
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.market import (
    ActiveFactorSnapshot,
    FactorSnapshot,
    StockFactor,
    _now_kst,
)
from backend.db.repositories._upsert import execute_upsert


class FactorRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def publish_snapshot(
        self,
        *,
        snapshot_id: str,
        trade_date: date,
        calculated_at: datetime,
        strategy_version: str,
        lineage: dict[str, Any],
        factors: Sequence[Mapping[str, Any]],
        activated_at: datetime | None = None,
    ) -> FactorSnapshot:
        self._validate_snapshot(lineage, factors)
        if self.session.in_transaction():
            return await self._publish(
                snapshot_id=snapshot_id,
                trade_date=trade_date,
                calculated_at=calculated_at,
                strategy_version=strategy_version,
                lineage=lineage,
                factors=factors,
                activated_at=activated_at,
            )
        async with self.session.begin():
            return await self._publish(
                snapshot_id=snapshot_id,
                trade_date=trade_date,
                calculated_at=calculated_at,
                strategy_version=strategy_version,
                lineage=lineage,
                factors=factors,
                activated_at=activated_at,
            )

    async def get_active_snapshot(
        self, trade_date: date, strategy_version: str
    ) -> FactorSnapshot | None:
        result = await self.session.execute(
            select(FactorSnapshot)
            .join(
                ActiveFactorSnapshot,
                ActiveFactorSnapshot.snapshot_id == FactorSnapshot.snapshot_id,
            )
            .where(
                ActiveFactorSnapshot.trade_date == trade_date,
                ActiveFactorSnapshot.strategy_version == strategy_version,
            )
        )
        return result.scalar_one_or_none()

    async def get_active_factors(
        self, trade_date: date, strategy_version: str
    ) -> list[StockFactor]:
        result = await self.session.execute(
            select(StockFactor)
            .join(
                ActiveFactorSnapshot,
                ActiveFactorSnapshot.snapshot_id == StockFactor.snapshot_id,
            )
            .where(
                ActiveFactorSnapshot.trade_date == trade_date,
                ActiveFactorSnapshot.strategy_version == strategy_version,
            )
            .order_by(StockFactor.symbol)
        )
        return list(result.scalars())

    async def _publish(
        self,
        *,
        snapshot_id: str,
        trade_date: date,
        calculated_at: datetime,
        strategy_version: str,
        lineage: dict[str, Any],
        factors: Sequence[Mapping[str, Any]],
        activated_at: datetime | None,
    ) -> FactorSnapshot:
        existing = await self.session.execute(
            select(FactorSnapshot.id).where(FactorSnapshot.snapshot_id == snapshot_id)
        )
        if existing.scalar_one_or_none() is not None:
            raise ValueError(f"Factor snapshot '{snapshot_id}' already exists")

        snapshot = FactorSnapshot(
            snapshot_id=snapshot_id,
            trade_date=trade_date,
            calculated_at=calculated_at,
            strategy_version=strategy_version,
            lineage=lineage,
            row_count=len(factors),
            created_at=_now_kst(),
        )
        self.session.add(snapshot)
        self.session.add_all(
            [
                StockFactor(
                    snapshot_id=snapshot_id,
                    symbol=str(row["symbol"]),
                    calc_date=row.get("calc_date", trade_date),
                    momentum_score=row.get("momentum_score"),
                    value_score=row.get("value_score"),
                    quality_score=row.get("quality_score"),
                    created_at=row.get("created_at", _now_kst()),
                )
                for row in factors
            ]
        )
        await self.session.flush()
        await execute_upsert(
            self.session,
            ActiveFactorSnapshot,
            {
                "trade_date": trade_date,
                "strategy_version": strategy_version,
                "snapshot_id": snapshot_id,
                "activated_at": activated_at or _now_kst(),
            },
            conflict_columns=("trade_date", "strategy_version"),
            update_columns=("snapshot_id", "activated_at"),
        )
        return snapshot

    @staticmethod
    def _validate_snapshot(
        lineage: dict[str, Any], factors: Sequence[Mapping[str, Any]]
    ) -> None:
        if not lineage:
            raise ValueError("Factor snapshot lineage must not be empty")
        if not factors:
            raise ValueError("Factor snapshot must contain at least one factor row")

        symbols: set[str] = set()
        score_names = ("momentum_score", "value_score", "quality_score")
        for row in factors:
            symbol = str(row.get("symbol", ""))
            if not symbol:
                raise ValueError("Every factor row must contain a symbol")
            if symbol in symbols:
                raise ValueError(f"Duplicate factor symbol '{symbol}'")
            symbols.add(symbol)
            for score_name in score_names:
                value = row.get(score_name)
                if value is not None and not isfinite(float(Decimal(str(value)))):
                    raise ValueError(f"Non-finite {score_name} for symbol '{symbol}'")
