"""CandidateOrderBuilder: converts trade intent deltas into candidate orders.

CRITICAL: Computed order quantity and price are used internally for risk
validation but are REDACTED in all external evidence outputs. Only boolean
validation fields and redacted notional hints are exposed.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from backend.logging_utils import get_logger
from backend.orders.tick_size import round_to_tick

logger = get_logger(__name__)


@dataclass(frozen=True)
class TradeIntentDeltaInput:
    """Input trade intent delta for candidate order building."""

    symbol: str
    side_hint: str
    current_weight: Decimal
    target_weight: Decimal
    weight_delta: Decimal
    max_notional_hint: Decimal
    strategy_id: str
    run_id: str


@dataclass(frozen=True)
class MarketDataInput:
    """Market data input for candidate order building."""

    symbol: str
    close_price_krw: Decimal
    avg_trading_value_20d_krw: Decimal


@dataclass(frozen=True)
class PortfolioDataInput:
    """Portfolio data input for candidate order building."""

    total_equity_krw: Decimal
    available_cash_krw: Decimal
    current_position_qty: int = 0
    sector: str | None = None
    theme: str | None = None
    sector_weights: dict[str, Decimal] = field(default_factory=dict)
    theme_weights: dict[str, Decimal] = field(default_factory=dict)


@dataclass(frozen=True)
class InternalCandidateOrder:
    """INTERNAL ONLY: computed candidate order with quantity and price.

    CRITICAL: This must NEVER be serialized or persisted externally.
    Only the redacted evidence fields are safe for external output.
    """

    symbol: str
    side: str
    decision: str
    quantity: int
    price: int
    notional_value: int
    target_weight: Decimal
    max_order_value: int
    order_reason: str
    run_id: str
    strategy_id: str
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BuilderResult:
    """Result of candidate order building."""

    status: str
    order: InternalCandidateOrder | None = None
    reason: str | None = None
    violation_codes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def quantity_valid(self) -> bool:
        return self.status == "PASS" and self.order is not None and self.order.quantity > 0

    @property
    def price_valid(self) -> bool:
        return self.status == "PASS" and self.order is not None and self.order.price > 0

    @property
    def notional_within_limit(self) -> bool:
        if self.order is None:
            return False
        return self.order.notional_value <= self.order.max_order_value

    @property
    def notional_hint_krw(self) -> Decimal:
        if self.order is None:
            return Decimal("0")
        return Decimal(str(self.order.notional_value))


class CandidateOrderBuilder:
    """Builds candidate orders from trade intent deltas.

    Computes quantity and price internally but exposes only redacted
    boolean validation fields in external evidence.
    """

    def __init__(
        self,
        *,
        max_single_order_value_krw: float = 2_000_000.0,
        max_liquidity_participation_rate: float = 0.005,
        max_position_weight: float = 0.15,
    ) -> None:
        self.max_single_order_value_krw = Decimal(str(max_single_order_value_krw))
        self.max_liquidity_participation_rate = Decimal(str(max_liquidity_participation_rate))
        self.max_position_weight = Decimal(str(max_position_weight))

    def build(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
    ) -> BuilderResult:
        """Build a candidate order from a trade intent delta."""
        if delta.side_hint == "HOLD":
            return BuilderResult(
                status="BLOCKED",
                reason="HOLD decision does not generate an order",
                violation_codes=["HOLD_NO_ORDER"],
            )

        if delta.symbol != market.symbol:
            return BuilderResult(
                status="BLOCKED",
                reason="Symbol mismatch between delta and market data",
                violation_codes=["SYMBOL_MISMATCH"],
            )

        price_raw = float(market.close_price_krw)
        if price_raw <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason="No valid price available",
                violation_codes=["PRICE_UNAVAILABLE"],
            )

        if delta.side_hint == "BUY":
            return self._build_buy(delta, market, portfolio, price_raw)
        elif delta.side_hint in ("SELL", "REDUCE"):
            return self._build_sell_reduce(delta, market, portfolio, price_raw)
        elif delta.side_hint == "EXIT":
            return self._build_exit(delta, market, portfolio, price_raw)
        else:
            return BuilderResult(
                status="BLOCKED",
                reason=f"Unsupported side_hint: {delta.side_hint}",
                violation_codes=["UNSUPPORTED_SIDE"],
            )

    def _build_buy(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
        price_raw: float,
    ) -> BuilderResult:
        warnings: list[str] = []

        if portfolio.available_cash_krw <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason="Insufficient cash for BUY",
                violation_codes=["INSUFFICIENT_CASH"],
            )

        buy_value = float(delta.weight_delta * portfolio.total_equity_krw)

        max_order_value = float(delta.max_notional_hint)
        caps: list[tuple[float, str]] = [
            (max_order_value, "MAX_ORDER_VALUE_CAPPED"),
            (float(self.max_single_order_value_krw), "MAX_SINGLE_ORDER_VALUE_CAPPED"),
            (float(portfolio.available_cash_krw), "CASH_LIMIT_CAPPED"),
        ]

        avg_trading_value = float(market.avg_trading_value_20d_krw)
        if avg_trading_value > 0:
            liquidity_cap = avg_trading_value * float(self.max_liquidity_participation_rate)
            caps.append((liquidity_cap, "LIQUIDITY_LIMIT_CAPPED"))

        for cap_value, cap_warning in caps:
            if cap_value > 0 and buy_value > cap_value:
                buy_value = cap_value
                warnings.append(cap_warning)

        price = round_to_tick(price_raw, "BUY")
        quantity = int(buy_value // price)

        post_limits: list[tuple[float, str]] = [
            (max_order_value, "POST_TICK_MAX_ORDER_VALUE_REDUCED"),
            (float(self.max_single_order_value_krw), "POST_TICK_MAX_SINGLE_ORDER_REDUCED"),
            (float(portfolio.available_cash_krw), "POST_TICK_CASH_REDUCED"),
        ]
        if avg_trading_value > 0:
            liq = avg_trading_value * float(self.max_liquidity_participation_rate)
            post_limits.append((liq, "POST_TICK_LIQUIDITY_REDUCED"))

        for limit, warning_code in post_limits:
            if limit > 0 and quantity * price > limit:
                quantity = int(limit // price)
                warnings.append(warning_code)

        if quantity <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason="BUY quantity is zero after applying all limits",
                violation_codes=["BUY_QUANTITY_ZERO"],
                warnings=warnings,
            )

        notional = quantity * price
        return BuilderResult(
            status="PASS",
            order=InternalCandidateOrder(
                symbol=delta.symbol,
                side="BUY",
                decision="BUY",
                quantity=quantity,
                price=price,
                notional_value=notional,
                target_weight=delta.target_weight,
                max_order_value=int(max_order_value),
                order_reason="BUY: target_weight allocation",
                run_id=delta.run_id,
                strategy_id=delta.strategy_id,
                warnings=warnings,
            ),
            warnings=warnings,
        )

    def _build_sell_reduce(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
        price_raw: float,
    ) -> BuilderResult:
        current_qty = portfolio.current_position_qty
        if current_qty <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason=f"{delta.side_hint} requires existing position but none found",
                violation_codes=[f"{delta.side_hint}_NO_POSITION"],
            )

        excess_weight = delta.current_weight - delta.target_weight
        if portfolio.total_equity_krw > 0 and price_raw > 0:
            sell_value = float(excess_weight * portfolio.total_equity_krw)
            price = round_to_tick(price_raw, "SELL")
            sell_qty = min(int(math.floor(sell_value / price)), current_qty)
        else:
            sell_qty = 0
            price = round_to_tick(price_raw, "SELL") if price_raw > 0 else 0

        if sell_qty <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason=f"{delta.side_hint} sell quantity is zero",
                violation_codes=["SELL_QUANTITY_ZERO"],
            )

        notional = sell_qty * price
        return BuilderResult(
            status="PASS",
            order=InternalCandidateOrder(
                symbol=delta.symbol,
                side="SELL",
                decision=delta.side_hint,
                quantity=sell_qty,
                price=price,
                notional_value=notional,
                target_weight=delta.target_weight,
                max_order_value=int(delta.max_notional_hint),
                order_reason=f"{delta.side_hint}: weight reduction",
                run_id=delta.run_id,
                strategy_id=delta.strategy_id,
            ),
        )

    def _build_exit(
        self,
        delta: TradeIntentDeltaInput,
        market: MarketDataInput,
        portfolio: PortfolioDataInput,
        price_raw: float,
    ) -> BuilderResult:
        current_qty = portfolio.current_position_qty
        if current_qty <= 0:
            return BuilderResult(
                status="BLOCKED",
                reason="EXIT requires existing position but none found",
                violation_codes=["EXIT_NO_POSITION"],
            )

        price = round_to_tick(price_raw, "SELL")
        notional = current_qty * price
        return BuilderResult(
            status="PASS",
            order=InternalCandidateOrder(
                symbol=delta.symbol,
                side="SELL",
                decision="EXIT",
                quantity=current_qty,
                price=price,
                notional_value=notional,
                target_weight=delta.target_weight,
                max_order_value=int(delta.max_notional_hint),
                order_reason="EXIT: full position liquidation",
                run_id=delta.run_id,
                strategy_id=delta.strategy_id,
            ),
        )
