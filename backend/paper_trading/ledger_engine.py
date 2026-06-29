"""In-memory paper ledger connected to P5J/P5I sanitized evidence."""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP

from backend.paper_trading.fill_engine import SimulatedFillEngine
from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperMarketSnapshot,
    PaperOrder,
    PaperOrderLineage,
    PaperOrderSide,
    PaperOrderStatus,
    PaperPosition,
    SimulatedFill,
    TERMINAL_PAPER_ORDER_STATUSES,
    paper_fingerprint,
)
from backend.trading.paper_e2e_contracts import assert_paper_e2e_ready
from backend.trading.paper_e2e_models import (
    PaperE2EManifest,
    PaperE2EStepName,
    RedactedPreflightSummary,
    redacted_preflight_fingerprint,
)


MONEY_QUANTUM = Decimal("0.01")
PRICE_QUANTUM = Decimal("0.01")


class PaperLedgerError(RuntimeError):
    """Raised when paper ledger input or a state transition fails closed."""


class PaperLedgerEngine:
    def __init__(
        self,
        *,
        p5j_manifest: PaperE2EManifest,
        starting_cash_krw: Decimal | int | str,
        initial_positions: list[PaperPosition] | None = None,
        created_at: datetime,
        fill_engine: SimulatedFillEngine | None = None,
    ) -> None:
        try:
            assert_paper_e2e_ready(p5j_manifest)
        except Exception as exc:
            raise PaperLedgerError("P5J_MANIFEST_NOT_PASS") from exc
        if created_at.tzinfo is None or created_at.utcoffset() is None:
            raise PaperLedgerError("PAPER_LEDGER_TIME_NOT_TIMEZONE_AWARE")
        starting_cash = _money(Decimal(str(starting_cash_krw)))
        if starting_cash < 0:
            raise PaperLedgerError("PAPER_STARTING_CASH_NEGATIVE")
        positions = initial_positions or []
        if len({position.symbol for position in positions}) != len(positions):
            raise PaperLedgerError("PAPER_POSITION_DUPLICATE_SYMBOL")

        self.p5j_manifest = p5j_manifest
        self.created_at = created_at
        self.updated_at = created_at
        self.starting_cash_krw = starting_cash
        self.cash_balance_krw = starting_cash
        self._opening_positions = [
            position.model_copy(deep=True)
            for position in sorted(positions, key=lambda item: item.symbol)
        ]
        self._positions = {position.symbol: position.model_copy(deep=True) for position in positions}
        self.starting_equity_krw = _money(
            starting_cash + sum(
                (position.market_value_krw for position in positions),
                Decimal("0"),
            )
        )
        self._orders: dict[str, PaperOrder] = {}
        self._fills: list[SimulatedFill] = []
        self.realized_pnl_krw = Decimal("0.00")
        self.total_commission_krw = Decimal("0.00")
        self.total_transaction_tax_krw = Decimal("0.00")
        self.total_slippage_cost_krw = Decimal("0.00")
        self.fill_engine = fill_engine or SimulatedFillEngine()
        self.ledger_id = "PL-" + paper_fingerprint(
            {
                "p5j_output_fingerprint": p5j_manifest.output_fingerprint,
                "starting_cash_krw": str(starting_cash),
                "starting_positions": [
                    position.model_dump(mode="json")
                    for position in sorted(positions, key=lambda item: item.symbol)
                ],
            }
        )[:24]

    def create_order(
        self,
        *,
        preflight: RedactedPreflightSummary,
        market: PaperMarketSnapshot,
        now: datetime,
        ttl: timedelta = timedelta(minutes=5),
    ) -> PaperOrder:
        self._validate_preflight(preflight=preflight, market=market, now=now)
        if ttl <= timedelta(0):
            raise PaperLedgerError("PAPER_ORDER_TTL_INVALID")
        side = _paper_side(preflight.side_hint)
        requested_quantity = int(
            (preflight.builder_notional_hint_krw / market.reference_price_krw).to_integral_value(
                rounding=ROUND_DOWN
            )
        )
        if requested_quantity <= 0:
            raise PaperLedgerError("PAPER_ORDER_QUANTITY_ZERO")
        if side is PaperOrderSide.SELL:
            position = self._positions.get(preflight.symbol)
            if position is None or position.quantity < requested_quantity:
                raise PaperLedgerError("PAPER_POSITION_INSUFFICIENT")
        else:
            estimated = self.fill_engine.cost_model.calculate(
                side=side,
                quantity=requested_quantity,
                reference_price_krw=market.reference_price_krw,
            )
            if self.cash_balance_krw + estimated.net_cash_impact_krw < 0:
                raise PaperLedgerError("PAPER_CASH_INSUFFICIENT")

        order_id = "PO-" + paper_fingerprint(
            {
                "p5j_output_fingerprint": self.p5j_manifest.output_fingerprint,
                "p5i_output_fingerprint": preflight.preflight_output_fingerprint,
                "symbol": preflight.symbol,
                "side": side.value,
                "quantity": requested_quantity,
                "reference_price": str(market.reference_price_krw),
            }
        )[:24]
        existing = self._orders.get(order_id)
        if existing is not None:
            return existing.model_copy(deep=True)

        lineage = PaperOrderLineage(
            p5j_run_id=self.p5j_manifest.run_id,
            p5j_output_fingerprint=self.p5j_manifest.output_fingerprint,
            p5j_lineage_fingerprint=self.p5j_manifest.lineage.lineage_fingerprint,
            p5i_output_fingerprint=preflight.preflight_output_fingerprint,
            p5i_summary_fingerprint=preflight.summary_fingerprint,
            strategy_id=preflight.strategy_id,
        )
        order = PaperOrder(
            paper_order_id=order_id,
            symbol=preflight.symbol,
            strategy_id=preflight.strategy_id,
            as_of_date=self.p5j_manifest.as_of_date,
            side=side,
            status=PaperOrderStatus.CREATED,
            requested_quantity=requested_quantity,
            remaining_quantity=requested_quantity,
            reference_price_krw=market.reference_price_krw,
            created_at=now,
            updated_at=now,
            expires_at=now + ttl,
            lineage=lineage,
            reason_codes=["P5J_PASS", "P5I_RISK_GUARD_PASS", "PAPER_ORDER_CREATED"],
        )
        self._orders[order_id] = order
        self.updated_at = now
        return order.model_copy(deep=True)

    def activate_order(self, paper_order_id: str, *, now: datetime) -> PaperOrder:
        order = self._order(paper_order_id)
        if order.status is not PaperOrderStatus.CREATED:
            raise PaperLedgerError("PAPER_ORDER_ACTIVATION_INVALID")
        if now >= order.expires_at:
            raise PaperLedgerError("PAPER_ORDER_EXPIRED")
        updated = _validated_order(
            order,
            status=PaperOrderStatus.ACTIVE,
            updated_at=now,
            reason_codes=sorted(set(order.reason_codes) | {"PAPER_ORDER_ACTIVE"}),
        )
        self._orders[paper_order_id] = updated
        self.updated_at = now
        return updated.model_copy(deep=True)

    def fill_order(
        self,
        paper_order_id: str,
        *,
        market: PaperMarketSnapshot,
        now: datetime,
        max_fill_quantity: int | None = None,
    ) -> SimulatedFill:
        order = self._order(paper_order_id)
        sequence = 1 + sum(
            fill.paper_order_id == paper_order_id for fill in self._fills
        )
        updated, fill = self.fill_engine.simulate(
            order=order,
            market=market,
            fill_sequence=sequence,
            now=now,
            max_fill_quantity=max_fill_quantity,
        )
        if fill.side is PaperOrderSide.BUY:
            if self.cash_balance_krw + fill.net_cash_impact_krw < 0:
                raise PaperLedgerError("PAPER_CASH_INSUFFICIENT")
        else:
            position = self._positions.get(fill.symbol)
            if position is None or position.quantity < fill.quantity:
                raise PaperLedgerError("PAPER_POSITION_INSUFFICIENT")

        self.cash_balance_krw = _money(
            self.cash_balance_krw + fill.net_cash_impact_krw
        )
        if fill.side is PaperOrderSide.BUY:
            self._apply_buy(fill=fill, market=market, now=now)
        else:
            self._apply_sell(fill=fill, market=market, now=now)
        self.total_commission_krw = _money(
            self.total_commission_krw + fill.commission_krw
        )
        self.total_transaction_tax_krw = _money(
            self.total_transaction_tax_krw + fill.transaction_tax_krw
        )
        self.total_slippage_cost_krw = _money(
            self.total_slippage_cost_krw + fill.slippage_cost_krw
        )
        self._orders[paper_order_id] = updated
        self._fills.append(fill)
        self.updated_at = now
        return fill

    def cancel_order(self, paper_order_id: str, *, now: datetime) -> PaperOrder:
        return self._close_order(
            paper_order_id,
            status=PaperOrderStatus.CANCELLED,
            now=now,
            reason_code="PAPER_ORDER_CANCELLED",
            require_expired=False,
        )

    def expire_order(self, paper_order_id: str, *, now: datetime) -> PaperOrder:
        return self._close_order(
            paper_order_id,
            status=PaperOrderStatus.EXPIRED,
            now=now,
            reason_code="PAPER_ORDER_EXPIRED",
            require_expired=True,
        )

    def snapshot(self, *, now: datetime | None = None) -> PaperLedgerSnapshot:
        updated_at = now or self.updated_at
        positions = sorted(self._positions.values(), key=lambda item: item.symbol)
        orders = sorted(self._orders.values(), key=lambda item: item.paper_order_id)
        fills = sorted(
            self._fills,
            key=lambda item: (item.paper_order_id, item.fill_sequence),
        )
        lineage_fingerprint = paper_fingerprint(
            {
                "p5j_output_fingerprint": self.p5j_manifest.output_fingerprint,
                "p5j_lineage_fingerprint": self.p5j_manifest.lineage.lineage_fingerprint,
                "order_lineages": [
                    order.lineage.model_dump(mode="json") for order in orders
                ],
            }
        )
        payload = {
            "ledger_id": self.ledger_id,
            "as_of_date": self.p5j_manifest.as_of_date.isoformat(),
            "starting_cash_krw": str(self.starting_cash_krw),
            "starting_equity_krw": str(self.starting_equity_krw),
            "cash_balance_krw": str(self.cash_balance_krw),
            "opening_positions": [
                position.model_dump(mode="json")
                for position in self._opening_positions
            ],
            "orders": [order.model_dump(mode="json") for order in orders],
            "fills": [fill.model_dump(mode="json") for fill in fills],
            "positions": [position.model_dump(mode="json") for position in positions],
            "realized_pnl_krw": str(self.realized_pnl_krw),
            "total_commission_krw": str(self.total_commission_krw),
            "total_transaction_tax_krw": str(self.total_transaction_tax_krw),
            "total_slippage_cost_krw": str(self.total_slippage_cost_krw),
            "lineage_fingerprint": lineage_fingerprint,
        }
        return PaperLedgerSnapshot(
            ledger_id=self.ledger_id,
            as_of_date=self.p5j_manifest.as_of_date,
            created_at=self.created_at,
            updated_at=updated_at,
            starting_cash_krw=self.starting_cash_krw,
            starting_equity_krw=self.starting_equity_krw,
            cash_balance_krw=self.cash_balance_krw,
            opening_positions=[
                position.model_copy(deep=True)
                for position in self._opening_positions
            ],
            orders=orders,
            fills=fills,
            positions=positions,
            realized_pnl_krw=self.realized_pnl_krw,
            total_commission_krw=self.total_commission_krw,
            total_transaction_tax_krw=self.total_transaction_tax_krw,
            total_slippage_cost_krw=self.total_slippage_cost_krw,
            lineage_fingerprint=lineage_fingerprint,
            output_fingerprint=paper_fingerprint(payload),
        )

    def _validate_preflight(
        self,
        *,
        preflight: RedactedPreflightSummary,
        market: PaperMarketSnapshot,
        now: datetime,
    ) -> None:
        if market.network_calls != 0:
            raise PaperLedgerError("PAPER_MARKET_NETWORK_CALLS_NOT_ZERO")
        if redacted_preflight_fingerprint(preflight) != preflight.summary_fingerprint:
            raise PaperLedgerError("P5I_PREFLIGHT_SUMMARY_TAMPERED")
        if market.as_of_date != self.p5j_manifest.as_of_date:
            raise PaperLedgerError("PAPER_MARKET_LINEAGE_MISMATCH")
        if market.symbol != preflight.symbol:
            raise PaperLedgerError("PAPER_MARKET_SYMBOL_MISMATCH")
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperLedgerError("PAPER_ORDER_TIME_NOT_TIMEZONE_AWARE")
        p5i_step = next(
            step
            for step in self.p5j_manifest.steps
            if step.stage is PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT
        )
        if p5i_step.output_fingerprint != preflight.preflight_output_fingerprint:
            raise PaperLedgerError("P5I_PREFLIGHT_LINEAGE_MISMATCH")
        if not preflight.risk_guard_allowed or preflight.risk_guard_status != "PASS":
            raise PaperLedgerError("P5I_RISK_GUARD_NOT_PASS")
        if "PREFLIGHT_PASS" not in preflight.reason_codes:
            raise PaperLedgerError("P5I_PREFLIGHT_REASON_MISSING")
        if preflight.builder_notional_hint_krw <= 0:
            raise PaperLedgerError("P5I_NOTIONAL_HINT_INVALID")

    def _apply_buy(
        self,
        *,
        fill: SimulatedFill,
        market: PaperMarketSnapshot,
        now: datetime,
    ) -> None:
        current = self._positions.get(fill.symbol)
        current_quantity = current.quantity if current else 0
        current_basis = (
            current.average_cost_krw * current.quantity
            if current is not None
            else Decimal("0")
        )
        new_quantity = current_quantity + fill.quantity
        new_basis = current_basis + fill.gross_notional_krw + fill.commission_krw
        average_cost = (new_basis / new_quantity).quantize(
            Decimal("0.0001"),
            rounding=ROUND_HALF_UP,
        )
        mark_price = _price(market.reference_price_krw)
        self._positions[fill.symbol] = PaperPosition(
            symbol=fill.symbol,
            quantity=new_quantity,
            average_cost_krw=average_cost,
            mark_price_krw=mark_price,
            market_value_krw=_money(mark_price * new_quantity),
            updated_at=now,
        )

    def _apply_sell(
        self,
        *,
        fill: SimulatedFill,
        market: PaperMarketSnapshot,
        now: datetime,
    ) -> None:
        current = self._positions[fill.symbol]
        cost_basis = _money(current.average_cost_krw * fill.quantity)
        realized = _money(fill.net_cash_impact_krw - cost_basis)
        self.realized_pnl_krw = _money(self.realized_pnl_krw + realized)
        remaining = current.quantity - fill.quantity
        if remaining == 0:
            self._positions.pop(fill.symbol)
            return
        mark_price = _price(market.reference_price_krw)
        self._positions[fill.symbol] = PaperPosition(
            symbol=fill.symbol,
            quantity=remaining,
            average_cost_krw=current.average_cost_krw,
            mark_price_krw=mark_price,
            market_value_krw=_money(mark_price * remaining),
            updated_at=now,
        )

    def _close_order(
        self,
        paper_order_id: str,
        *,
        status: PaperOrderStatus,
        now: datetime,
        reason_code: str,
        require_expired: bool,
    ) -> PaperOrder:
        order = self._order(paper_order_id)
        if order.status in TERMINAL_PAPER_ORDER_STATUSES:
            raise PaperLedgerError("PAPER_ORDER_TERMINAL")
        if require_expired and now < order.expires_at:
            raise PaperLedgerError("PAPER_ORDER_NOT_EXPIRED")
        updated = _validated_order(
            order,
            status=status,
            updated_at=now,
            reason_codes=sorted(set(order.reason_codes) | {reason_code}),
        )
        self._orders[paper_order_id] = updated
        self.updated_at = now
        return updated.model_copy(deep=True)

    def _order(self, paper_order_id: str) -> PaperOrder:
        try:
            return self._orders[paper_order_id]
        except KeyError as exc:
            raise PaperLedgerError("PAPER_ORDER_NOT_FOUND") from exc


def _paper_side(side_hint: str) -> PaperOrderSide:
    normalized = side_hint.strip().upper()
    if normalized == "BUY":
        return PaperOrderSide.BUY
    if normalized in {"SELL", "REDUCE", "EXIT"}:
        return PaperOrderSide.SELL
    raise PaperLedgerError("PAPER_ORDER_SIDE_NOT_ACTIONABLE")


def _validated_order(order: PaperOrder, **updates) -> PaperOrder:
    return PaperOrder.model_validate(
        order.model_copy(update=updates).model_dump(mode="python")
    )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _price(value: Decimal) -> Decimal:
    return Decimal(value).quantize(PRICE_QUANTUM, rounding=ROUND_HALF_UP)
