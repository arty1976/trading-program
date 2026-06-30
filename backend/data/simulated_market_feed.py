"""Simulated market data feed for P6A paper trading fill engine.

Produces PaperMarketSnapshot instances from deterministic fixture data.
Never makes network calls. Enforces NO_TRADE on missing data.
"""

from __future__ import annotations

from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, model_validator

from backend.logging_utils import get_logger
from backend.paper_trading.ledger_models import PaperMarketSnapshot

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


class SimulatedMarketFeedError(RuntimeError):
    """Raised when simulated market data is missing or invalid."""


class MarketFeedResult(BaseModel):
    """Result of a simulated market feed request."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot: PaperMarketSnapshot | None = None
    no_trade: bool = False
    reason: str | None = None
    network_calls: Literal[0] = 0

    @model_validator(mode="after")
    def validate_result(self) -> "MarketFeedResult":
        if self.no_trade:
            if self.snapshot is not None or not self.reason:
                raise ValueError("NO_TRADE market feed result requires only a reason")
        elif self.snapshot is None or self.reason is not None:
            raise ValueError("PASS market feed result requires a snapshot only")
        return self


class SimulatedMarketFeed:
    """Deterministic simulated market data feed for paper trading.

    Produces PaperMarketSnapshot instances from fixture data.
    Never makes network calls. All data is deterministic.
    Enforces NO_TRADE on missing data by raising SimulatedMarketFeedError.
    """

    def __init__(self) -> None:
        self._network_calls = 0

    @property
    def network_calls(self) -> int:
        return self._network_calls

    def create_snapshot(
        self,
        *,
        symbol: str,
        as_of_date: date,
        reference_price_krw: Decimal | int | str | None,
        available_quantity: int = 1_000_000,
        observed_at: datetime | None = None,
    ) -> PaperMarketSnapshot:
        """Create a PaperMarketSnapshot from fixture data.

        Returns a PaperMarketSnapshot with network_calls=0 and source='fixture'.
        Raises SimulatedMarketFeedError if required data is missing or invalid.
        """
        if reference_price_krw is None or reference_price_krw == "":
            raise SimulatedMarketFeedError(
                f"MISSING_REFERENCE_PRICE:{symbol}:reference_price_krw is required"
            )

        try:
            price = Decimal(str(reference_price_krw))
        except (InvalidOperation, ValueError) as exc:
            raise SimulatedMarketFeedError(
                f"INVALID_REFERENCE_PRICE:{symbol}:cannot parse reference_price_krw"
            ) from exc

        if price <= 0:
            raise SimulatedMarketFeedError(
                f"INVALID_REFERENCE_PRICE:{symbol}:reference_price_krw must be positive"
            )

        if available_quantity < 0:
            raise SimulatedMarketFeedError(
                f"INVALID_AVAILABLE_QUANTITY:{symbol}:available_quantity must be non-negative"
            )

        timestamp = observed_at or datetime.combine(
            as_of_date,
            time(15, 30),
            tzinfo=KST,
        )
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise SimulatedMarketFeedError(
                f"INVALID_OBSERVED_AT:{symbol}:observed_at must be timezone-aware"
            )
        timestamp = timestamp.astimezone(KST)

        self._network_calls = 0

        return PaperMarketSnapshot(
            symbol=symbol,
            as_of_date=as_of_date,
            observed_at=timestamp,
            reference_price_krw=price,
            available_quantity=available_quantity,
            network_calls=0,
            source="fixture",
        )

    def create_snapshot_from_ohlcv(
        self,
        *,
        symbol: str,
        as_of_date: date,
        ohlcv_record: dict[str, Any] | None,
        available_quantity: int | None = None,
        observed_at: datetime | None = None,
    ) -> PaperMarketSnapshot:
        """Create a PaperMarketSnapshot from an OHLCV fixture record.

        Uses close_price as reference_price_krw.
        Raises SimulatedMarketFeedError if required OHLCV fields are missing.
        """
        if ohlcv_record is None:
            raise SimulatedMarketFeedError(
                f"MISSING_OHLCV_RECORD:{symbol}:ohlcv_record is None"
            )
        record_symbol = ohlcv_record.get("symbol")
        if record_symbol is not None and str(record_symbol) != symbol:
            raise SimulatedMarketFeedError(
                f"OHLCV_SYMBOL_MISMATCH:{symbol}:record symbol={record_symbol}"
            )
        record_date = ohlcv_record.get("trade_date")
        if record_date is not None and str(record_date) != as_of_date.isoformat():
            raise SimulatedMarketFeedError(
                f"OHLCV_DATE_MISMATCH:{symbol}:record date={record_date}"
            )

        close_price = ohlcv_record.get("close_price")
        if close_price is None:
            raise SimulatedMarketFeedError(
                f"MISSING_CLOSE_PRICE:{symbol}:close_price field is missing"
            )

        if available_quantity is None:
            volume = ohlcv_record.get("volume")
            if volume is None or not str(volume).strip():
                raise SimulatedMarketFeedError(
                    f"MISSING_VOLUME:{symbol}:volume is required"
                )
            try:
                available_quantity = int(volume)
            except (TypeError, ValueError) as exc:
                raise SimulatedMarketFeedError(
                    f"INVALID_VOLUME:{symbol}:cannot parse volume"
                ) from exc
            if available_quantity <= 0:
                raise SimulatedMarketFeedError(
                    f"INVALID_VOLUME:{symbol}:volume must be positive"
                )

        return self.create_snapshot(
            symbol=symbol,
            as_of_date=as_of_date,
            reference_price_krw=close_price,
            available_quantity=available_quantity,
            observed_at=observed_at,
        )

    def safe_create_snapshot(
        self,
        *,
        symbol: str,
        as_of_date: date,
        reference_price_krw: Decimal | int | str | None,
        available_quantity: int = 1_000_000,
        observed_at: datetime | None = None,
    ) -> MarketFeedResult:
        """Create a snapshot, returning MarketFeedResult instead of raising.

        On failure, returns MarketFeedResult with no_trade=True.
        """
        try:
            snapshot = self.create_snapshot(
                symbol=symbol,
                as_of_date=as_of_date,
                reference_price_krw=reference_price_krw,
                available_quantity=available_quantity,
                observed_at=observed_at,
            )
            return MarketFeedResult(snapshot=snapshot, network_calls=0)
        except SimulatedMarketFeedError as exc:
            logger.warning("Simulated market feed NO_TRADE: %s", str(exc))
            return MarketFeedResult(
                no_trade=True,
                reason=str(exc),
                network_calls=0,
            )

    def safe_create_snapshot_from_ohlcv(
        self,
        *,
        symbol: str,
        as_of_date: date,
        ohlcv_record: dict[str, Any] | None,
        available_quantity: int | None = None,
        observed_at: datetime | None = None,
    ) -> MarketFeedResult:
        """Create a snapshot from OHLCV, returning MarketFeedResult.

        On failure, returns MarketFeedResult with no_trade=True.
        """
        try:
            snapshot = self.create_snapshot_from_ohlcv(
                symbol=symbol,
                as_of_date=as_of_date,
                ohlcv_record=ohlcv_record,
                available_quantity=available_quantity,
                observed_at=observed_at,
            )
            return MarketFeedResult(snapshot=snapshot, network_calls=0)
        except SimulatedMarketFeedError as exc:
            logger.warning("Simulated market feed NO_TRADE: %s", str(exc))
            return MarketFeedResult(
                no_trade=True,
                reason=str(exc),
                network_calls=0,
            )
