from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.market import MarketRegimeSnapshot, _now_kst
from backend.db.repositories._upsert import execute_upsert


class MarketRegimeRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_snapshot(
        self,
        *,
        regime_date: date,
        strategy_version: str,
        snapshot_id: str,
        state: str,
        confidence: Decimal | float,
        calculated_at: datetime,
        lineage: dict[str, Any],
    ) -> MarketRegimeSnapshot:
        values = {
            "regime_date": regime_date,
            "strategy_version": strategy_version,
            "snapshot_id": snapshot_id,
            "state": state,
            "confidence": confidence,
            "calculated_at": calculated_at,
            "lineage": lineage,
            "created_at": _now_kst(),
        }
        await execute_upsert(
            self.session,
            MarketRegimeSnapshot,
            values,
            conflict_columns=("regime_date", "strategy_version", "snapshot_id"),
            update_columns=("state", "confidence", "calculated_at", "lineage"),
        )
        result = await self.session.execute(
            select(MarketRegimeSnapshot).where(
                MarketRegimeSnapshot.regime_date == regime_date,
                MarketRegimeSnapshot.strategy_version == strategy_version,
                MarketRegimeSnapshot.snapshot_id == snapshot_id,
            )
        )
        return result.scalar_one()

    async def get_latest(
        self,
        regime_date: date,
        strategy_version: str,
        *,
        as_of: datetime | None = None,
    ) -> MarketRegimeSnapshot | None:
        statement = select(MarketRegimeSnapshot).where(
            MarketRegimeSnapshot.regime_date == regime_date,
            MarketRegimeSnapshot.strategy_version == strategy_version,
        )
        if as_of is not None:
            statement = statement.where(MarketRegimeSnapshot.calculated_at <= as_of)
        result = await self.session.execute(
            statement.order_by(MarketRegimeSnapshot.calculated_at.desc()).limit(1)
        )
        return result.scalar_one_or_none()
