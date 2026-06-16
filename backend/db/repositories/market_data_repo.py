from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.models.market import (
    CorporateAction,
    CorporateDisclosure,
    DisclosureCorrection,
    FinancialFact,
    FinancialReport,
    IndexFuturesDaily,
    MarketDailyPrice,
    StockFuturesDaily,
    StockStatusEvent,
    _now_kst,
)
from backend.db.repositories._upsert import execute_upsert


@dataclass(frozen=True)
class AdjustedDailyPrice:
    symbol: str
    trade_date: date
    adjustment_factor: Decimal
    raw_open: Decimal
    raw_high: Decimal
    raw_low: Decimal
    raw_close: Decimal
    adjusted_open: Decimal
    adjusted_high: Decimal
    adjusted_low: Decimal
    adjusted_close: Decimal
    volume: int


class MarketDataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def upsert_daily_prices(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return await self._mutable_upsert(
            MarketDailyPrice,
            rows,
            conflict_columns=("symbol", "trade_date"),
            update_columns=(
                "open_price",
                "high_price",
                "low_price",
                "close_price",
                "volume",
            ),
        )

    async def upsert_stock_futures(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return await self._mutable_upsert(
            StockFuturesDaily,
            rows,
            conflict_columns=("symbol", "trade_date"),
            update_columns=("close_price", "open_interest", "volume"),
        )

    async def upsert_index_futures(self, rows: Sequence[Mapping[str, Any]]) -> int:
        return await self._mutable_upsert(
            IndexFuturesDaily,
            rows,
            conflict_columns=("symbol", "trade_date"),
            update_columns=("close_price", "open_interest", "volume"),
        )

    async def insert_corporate_actions(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            CorporateAction,
            rows,
            conflict_columns=("symbol", "event_type", "effective_at", "version"),
        )

    async def insert_disclosures(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            CorporateDisclosure,
            rows,
            conflict_columns=("source", "announcement_id", "version"),
        )

    async def insert_disclosure_corrections(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            DisclosureCorrection,
            rows,
            conflict_columns=("original_disclosure_id", "corrected_disclosure_id"),
        )

    async def insert_financial_reports(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            FinancialReport,
            rows,
            conflict_columns=("symbol", "year", "quarter", "report_type", "version"),
        )

    async def insert_financial_facts(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            FinancialFact,
            rows,
            conflict_columns=("report_id", "account_name", "period_end"),
        )

    async def insert_stock_status_events(
        self, rows: Sequence[Mapping[str, Any]]
    ) -> int:
        return await self._immutable_insert(
            StockStatusEvent,
            rows,
            conflict_columns=("symbol", "event_type", "start_date", "known_at"),
        )

    async def get_adjusted_prices(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
        as_of: datetime,
    ) -> list[AdjustedDailyPrice]:
        price_result = await self.session.execute(
            select(MarketDailyPrice)
            .where(
                MarketDailyPrice.symbol == symbol,
                MarketDailyPrice.trade_date >= start_date,
                MarketDailyPrice.trade_date <= end_date,
            )
            .order_by(MarketDailyPrice.trade_date)
        )
        action_result = await self.session.execute(
            select(CorporateAction)
            .where(
                CorporateAction.symbol == symbol,
                CorporateAction.known_at <= as_of,
                CorporateAction.effective_at > start_date,
            )
            .order_by(
                CorporateAction.event_type,
                CorporateAction.effective_at,
                CorporateAction.version,
            )
        )

        latest_actions: dict[tuple[str, date], CorporateAction] = {}
        for action in action_result.scalars():
            key = (action.event_type, action.effective_at)
            current = latest_actions.get(key)
            if current is None or action.version > current.version:
                latest_actions[key] = action

        adjusted: list[AdjustedDailyPrice] = []
        for price in price_result.scalars():
            factor = Decimal("1")
            for action in latest_actions.values():
                if price.trade_date < action.effective_at:
                    factor *= Decimal(action.adjustment_factor)
            raw_open = Decimal(price.open_price)
            raw_high = Decimal(price.high_price)
            raw_low = Decimal(price.low_price)
            raw_close = Decimal(price.close_price)
            adjusted.append(
                AdjustedDailyPrice(
                    symbol=price.symbol,
                    trade_date=price.trade_date,
                    adjustment_factor=factor,
                    raw_open=raw_open,
                    raw_high=raw_high,
                    raw_low=raw_low,
                    raw_close=raw_close,
                    adjusted_open=raw_open * factor,
                    adjusted_high=raw_high * factor,
                    adjusted_low=raw_low * factor,
                    adjusted_close=raw_close * factor,
                    volume=price.volume,
                )
            )
        return adjusted

    async def _mutable_upsert(
        self,
        model: type[Any],
        rows: Sequence[Mapping[str, Any]],
        *,
        conflict_columns: Sequence[str],
        update_columns: Sequence[str],
    ) -> int:
        if not rows:
            return 0
        prepared = [dict(row, created_at=row.get("created_at", _now_kst())) for row in rows]
        return await execute_upsert(
            self.session,
            model,
            prepared,
            conflict_columns=conflict_columns,
            update_columns=update_columns,
        )

    async def _immutable_insert(
        self,
        model: type[Any],
        rows: Sequence[Mapping[str, Any]],
        *,
        conflict_columns: Sequence[str],
    ) -> int:
        if not rows:
            return 0
        prepared = [dict(row, created_at=row.get("created_at", _now_kst())) for row in rows]
        return await execute_upsert(
            self.session,
            model,
            prepared,
            conflict_columns=conflict_columns,
        )
