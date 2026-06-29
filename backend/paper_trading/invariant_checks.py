"""Pure invariant checks for P6A paper ledger, fills, positions, and PnL."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperOrderSide,
    PaperOrderStatus,
    PaperPnLSnapshot,
    calculate_paper_ledger_output_fingerprint,
    calculate_paper_pnl_output_fingerprint,
    paper_fingerprint,
)
from backend.paper_trading.reconciliation_models import (
    InvariantCode,
    InvariantFinding,
)


MONEY_QUANTUM = Decimal("0.01")
COST_BASIS_QUANTUM = Decimal("0.0001")


@dataclass(frozen=True)
class ReplayedPosition:
    symbol: str
    quantity: int
    average_cost_krw: Decimal
    mark_price_krw: Decimal
    market_value_krw: Decimal


@dataclass(frozen=True)
class ReplayedFinancialState:
    cash_balance_krw: Decimal
    positions: dict[str, ReplayedPosition]
    realized_pnl_krw: Decimal
    total_commission_krw: Decimal
    total_transaction_tax_krw: Decimal
    total_slippage_cost_krw: Decimal


def check_ledger_invariants(
    *,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
) -> list[InvariantFinding]:
    findings: list[InvariantFinding] = []

    if ledger.network_calls != 0 or pnl.network_calls != 0:
        _add(findings, InvariantCode.NETWORK_CALLS_NOT_ZERO, detail="Network count is nonzero")
    if ledger.oms_submit_attempted:
        _add(findings, InvariantCode.OMS_SUBMIT_ATTEMPTED, detail="OMS submit was attempted")
    if ledger.cash_balance_krw < 0:
        _add(
            findings,
            InvariantCode.NEGATIVE_CASH,
            expected=">=0",
            actual=ledger.cash_balance_krw,
            detail="Paper cash balance is negative",
        )
    if calculate_paper_ledger_output_fingerprint(ledger) != ledger.output_fingerprint:
        _add(
            findings,
            InvariantCode.LEDGER_FINGERPRINT_MISMATCH,
            expected=calculate_paper_ledger_output_fingerprint(ledger),
            actual=ledger.output_fingerprint,
            detail="Paper ledger fingerprint does not match content",
        )
    if calculate_paper_pnl_output_fingerprint(pnl) != pnl.output_fingerprint:
        _add(
            findings,
            InvariantCode.PNL_FINGERPRINT_MISMATCH,
            expected=calculate_paper_pnl_output_fingerprint(pnl),
            actual=pnl.output_fingerprint,
            detail="Paper PnL fingerprint does not match content",
        )
    if pnl.ledger_id != ledger.ledger_id or pnl.ledger_output_fingerprint != ledger.output_fingerprint:
        _add(
            findings,
            InvariantCode.PNL_LEDGER_MISMATCH,
            expected=ledger.output_fingerprint,
            actual=pnl.ledger_output_fingerprint,
            detail="PnL snapshot is not bound to the ledger snapshot",
        )

    orders_by_id = {order.paper_order_id: order for order in ledger.orders}
    order_id_counts = Counter(order.paper_order_id for order in ledger.orders)
    for order_id, count in order_id_counts.items():
        if count > 1:
            _add(
                findings,
                InvariantCode.DUPLICATE_ORDER_ID,
                entity_id=order_id,
                expected=1,
                actual=count,
                detail="Paper order ID appears more than once",
            )

    fill_id_counts = Counter(fill.simulated_fill_id for fill in ledger.fills)
    for fill_id, count in fill_id_counts.items():
        if count > 1:
            _add(
                findings,
                InvariantCode.DUPLICATE_FILL_ID,
                entity_id=fill_id,
                expected=1,
                actual=count,
                detail="Simulated fill ID appears more than once",
            )

    fills_by_order: dict[str, list] = defaultdict(list)
    for fill in ledger.fills:
        order = orders_by_id.get(fill.paper_order_id)
        if order is None:
            _add(
                findings,
                InvariantCode.ORPHAN_FILL,
                entity_id=fill.simulated_fill_id,
                expected="known paper_order_id",
                actual=fill.paper_order_id,
                detail="Simulated fill references no paper order",
            )
            continue
        fills_by_order[fill.paper_order_id].append(fill)
        if fill.symbol != order.symbol or fill.side is not order.side:
            _add(
                findings,
                InvariantCode.FILL_ORDER_MISMATCH,
                entity_id=fill.simulated_fill_id,
                detail="Fill symbol or side differs from paper order",
            )
        expected_fill_id = "SF-" + paper_fingerprint(
            {
                "paper_order_id": fill.paper_order_id,
                "fill_sequence": fill.fill_sequence,
                "quantity": fill.quantity,
                "market_fingerprint": fill.market_input_fingerprint,
            }
        )[:24]
        if fill.simulated_fill_id != expected_fill_id:
            _add(
                findings,
                InvariantCode.FILL_ID_MISMATCH,
                entity_id=fill.simulated_fill_id,
                expected=expected_fill_id,
                actual=fill.simulated_fill_id,
                detail="Simulated fill ID is not deterministic",
            )
        _check_fill_arithmetic(fill, findings)

    for order in ledger.orders:
        fills = sorted(fills_by_order.get(order.paper_order_id, []), key=lambda item: item.fill_sequence)
        _check_order_aggregate(order, fills, findings)

    replayed = replay_financial_state(ledger=ledger, findings=findings)
    _check_ledger_totals(ledger=ledger, replayed=replayed, findings=findings)
    _check_positions(ledger=ledger, replayed=replayed, findings=findings)
    _check_pnl(ledger=ledger, pnl=pnl, findings=findings)
    return sorted(
        findings,
        key=lambda item: (item.code.value, item.entity_id or "", item.detail),
    )


def replay_financial_state(
    *,
    ledger: PaperLedgerSnapshot,
    findings: list[InvariantFinding] | None = None,
) -> ReplayedFinancialState:
    findings = findings if findings is not None else []
    positions: dict[str, dict[str, Decimal | int]] = {}
    for position in ledger.opening_positions:
        if position.quantity < 0:
            _add(
                findings,
                InvariantCode.NEGATIVE_POSITION,
                entity_id=position.symbol,
                actual=position.quantity,
                detail="Opening position quantity is negative",
            )
        positions[position.symbol] = {
            "quantity": position.quantity,
            "average_cost": position.average_cost_krw,
            "mark_price": position.mark_price_krw,
        }

    cash = ledger.starting_cash_krw
    realized = Decimal("0")
    commission = Decimal("0")
    tax = Decimal("0")
    slippage = Decimal("0")
    for fill in sorted(
        ledger.fills,
        key=lambda item: (item.filled_at, item.paper_order_id, item.fill_sequence),
    ):
        cash += fill.net_cash_impact_krw
        commission += fill.commission_krw
        tax += fill.transaction_tax_krw
        slippage += fill.slippage_cost_krw
        current = positions.get(
            fill.symbol,
            {
                "quantity": 0,
                "average_cost": Decimal("0"),
                "mark_price": fill.reference_price_krw,
            },
        )
        current_quantity = int(current["quantity"])
        current_average = Decimal(current["average_cost"])
        if fill.side is PaperOrderSide.BUY:
            new_quantity = current_quantity + fill.quantity
            basis = current_average * current_quantity
            basis += fill.gross_notional_krw + fill.commission_krw
            current = {
                "quantity": new_quantity,
                "average_cost": (basis / new_quantity).quantize(
                    COST_BASIS_QUANTUM,
                    rounding=ROUND_HALF_UP,
                ),
                "mark_price": fill.reference_price_krw,
            }
        else:
            if current_quantity < fill.quantity:
                _add(
                    findings,
                    InvariantCode.NEGATIVE_POSITION,
                    entity_id=fill.symbol,
                    expected=f">={fill.quantity}",
                    actual=current_quantity,
                    detail="SELL fill exceeds replayed position",
                )
            cost_basis = _money(current_average * fill.quantity)
            realized += _money(fill.net_cash_impact_krw - cost_basis)
            current = {
                "quantity": current_quantity - fill.quantity,
                "average_cost": current_average,
                "mark_price": fill.reference_price_krw,
            }
        if int(current["quantity"]) == 0:
            positions.pop(fill.symbol, None)
        else:
            positions[fill.symbol] = current

    replayed_positions = {
        symbol: ReplayedPosition(
            symbol=symbol,
            quantity=int(value["quantity"]),
            average_cost_krw=Decimal(value["average_cost"]),
            mark_price_krw=Decimal(value["mark_price"]),
            market_value_krw=_money(
                Decimal(value["mark_price"]) * int(value["quantity"])
            ),
        )
        for symbol, value in sorted(positions.items())
    }
    return ReplayedFinancialState(
        cash_balance_krw=_money(cash),
        positions=replayed_positions,
        realized_pnl_krw=_money(realized),
        total_commission_krw=_money(commission),
        total_transaction_tax_krw=_money(tax),
        total_slippage_cost_krw=_money(slippage),
    )


def _check_fill_arithmetic(fill, findings: list[InvariantFinding]) -> None:
    gross = _money(fill.execution_price_krw * fill.quantity)
    slippage = _money(abs(fill.execution_price_krw - fill.reference_price_krw) * fill.quantity)
    expected_cash = (
        -(fill.gross_notional_krw + fill.commission_krw)
        if fill.side is PaperOrderSide.BUY
        else fill.gross_notional_krw - fill.commission_krw - fill.transaction_tax_krw
    )
    if fill.gross_notional_krw != gross or fill.slippage_cost_krw != slippage:
        _add(
            findings,
            InvariantCode.COST_MISMATCH,
            entity_id=fill.simulated_fill_id,
            detail="Fill gross notional or slippage does not reconcile",
        )
    if fill.net_cash_impact_krw != _money(expected_cash):
        _add(
            findings,
            InvariantCode.CASH_MISMATCH,
            entity_id=fill.simulated_fill_id,
            expected=_money(expected_cash),
            actual=fill.net_cash_impact_krw,
            detail="Fill net cash impact does not reconcile",
        )
    if fill.side is PaperOrderSide.BUY and fill.transaction_tax_krw != 0:
        _add(
            findings,
            InvariantCode.COST_MISMATCH,
            entity_id=fill.simulated_fill_id,
            expected=0,
            actual=fill.transaction_tax_krw,
            detail="BUY fill cannot carry transaction tax",
        )


def _check_order_aggregate(order, fills, findings: list[InvariantFinding]) -> None:
    sequences = [fill.fill_sequence for fill in fills]
    if sequences != list(range(1, len(fills) + 1)):
        _add(
            findings,
            InvariantCode.FILL_SEQUENCE_INVALID,
            entity_id=order.paper_order_id,
            expected=list(range(1, len(fills) + 1)),
            actual=sequences,
            detail="Fill sequence is not contiguous",
        )
    filled = sum(fill.quantity for fill in fills)
    if filled > order.requested_quantity:
        _add(
            findings,
            InvariantCode.OVERFILL,
            entity_id=order.paper_order_id,
            expected=order.requested_quantity,
            actual=filled,
            detail="Fill quantity exceeds requested quantity",
        )
    if order.filled_quantity != filled or order.remaining_quantity != order.requested_quantity - filled:
        _add(
            findings,
            InvariantCode.ORDER_QUANTITY_MISMATCH,
            entity_id=order.paper_order_id,
            expected=f"filled={filled},remaining={order.requested_quantity - filled}",
            actual=f"filled={order.filled_quantity},remaining={order.remaining_quantity}",
            detail="Paper order quantities do not match fills",
        )

    allowed_statuses: set[PaperOrderStatus]
    if filled == 0:
        allowed_statuses = {
            PaperOrderStatus.CREATED,
            PaperOrderStatus.ACTIVE,
            PaperOrderStatus.CANCELLED,
            PaperOrderStatus.EXPIRED,
        }
    elif filled < order.requested_quantity:
        allowed_statuses = {
            PaperOrderStatus.PARTIALLY_FILLED,
            PaperOrderStatus.CANCELLED,
            PaperOrderStatus.EXPIRED,
        }
    else:
        allowed_statuses = {PaperOrderStatus.FILLED}
    if order.status not in allowed_statuses:
        _add(
            findings,
            InvariantCode.ORDER_STATUS_INVALID,
            entity_id=order.paper_order_id,
            expected=sorted(status.value for status in allowed_statuses),
            actual=order.status.value,
            detail="Paper order status is inconsistent with fills",
        )

    gross = _money(sum((fill.gross_notional_krw for fill in fills), Decimal("0")))
    commission = _money(sum((fill.commission_krw for fill in fills), Decimal("0")))
    tax = _money(sum((fill.transaction_tax_krw for fill in fills), Decimal("0")))
    slippage = _money(sum((fill.slippage_cost_krw for fill in fills), Decimal("0")))
    cash = _money(sum((fill.net_cash_impact_krw for fill in fills), Decimal("0")))
    if (
        order.gross_filled_notional_krw != gross
        or order.commission_krw != commission
        or order.transaction_tax_krw != tax
        or order.slippage_cost_krw != slippage
        or order.net_cash_flow_krw != cash
    ):
        _add(
            findings,
            InvariantCode.ORDER_AGGREGATE_MISMATCH,
            entity_id=order.paper_order_id,
            detail="Paper order aggregate values differ from fills",
        )
    expected_average = gross / filled if filled else None
    if expected_average != order.average_fill_price_krw:
        _add(
            findings,
            InvariantCode.ORDER_AGGREGATE_MISMATCH,
            entity_id=order.paper_order_id,
            expected=expected_average,
            actual=order.average_fill_price_krw,
            detail="Paper order average fill price differs from fills",
        )


def _check_ledger_totals(*, ledger, replayed, findings) -> None:
    if ledger.cash_balance_krw != replayed.cash_balance_krw:
        _add(
            findings,
            InvariantCode.CASH_MISMATCH,
            expected=replayed.cash_balance_krw,
            actual=ledger.cash_balance_krw,
            detail="Ledger cash does not equal opening cash plus fill cash impacts",
        )
    if (
        ledger.total_commission_krw != replayed.total_commission_krw
        or ledger.total_transaction_tax_krw != replayed.total_transaction_tax_krw
        or ledger.total_slippage_cost_krw != replayed.total_slippage_cost_krw
    ):
        _add(
            findings,
            InvariantCode.COST_MISMATCH,
            detail="Ledger cost totals do not equal fill cost totals",
        )
    if ledger.realized_pnl_krw != replayed.realized_pnl_krw:
        _add(
            findings,
            InvariantCode.REALIZED_PNL_MISMATCH,
            expected=replayed.realized_pnl_krw,
            actual=ledger.realized_pnl_krw,
            detail="Ledger realized PnL does not match fill replay",
        )


def _check_positions(*, ledger, replayed, findings) -> None:
    current = {position.symbol: position for position in ledger.positions}
    for position in ledger.positions:
        if position.quantity < 0:
            _add(
                findings,
                InvariantCode.NEGATIVE_POSITION,
                entity_id=position.symbol,
                actual=position.quantity,
                detail="Current paper position is negative",
            )
    if set(current) != set(replayed.positions):
        _add(
            findings,
            InvariantCode.POSITION_MISMATCH,
            expected=sorted(replayed.positions),
            actual=sorted(current),
            detail="Current position symbols differ from replay",
        )
    for symbol in set(current) & set(replayed.positions):
        actual = current[symbol]
        expected = replayed.positions[symbol]
        if (
            actual.quantity != expected.quantity
            or actual.average_cost_krw != expected.average_cost_krw
            or actual.mark_price_krw != expected.mark_price_krw
            or actual.market_value_krw != expected.market_value_krw
        ):
            _add(
                findings,
                InvariantCode.POSITION_MISMATCH,
                entity_id=symbol,
                detail="Current position values differ from fill replay",
            )


def _check_pnl(*, ledger, pnl, findings) -> None:
    if pnl.cash_balance_krw != ledger.cash_balance_krw:
        _add(
            findings,
            InvariantCode.PNL_MISMATCH,
            expected=ledger.cash_balance_krw,
            actual=pnl.cash_balance_krw,
            detail="PnL cash differs from ledger cash",
        )
    positions = {position.symbol: position for position in ledger.positions}
    if set(pnl.mark_prices_krw) != set(positions):
        _add(
            findings,
            InvariantCode.UNREALIZED_PNL_MISMATCH,
            expected=sorted(positions),
            actual=sorted(pnl.mark_prices_krw),
            detail="PnL mark symbols differ from open positions",
        )
        return
    market_value = _money(
        sum(
            (
                pnl.mark_prices_krw[symbol] * position.quantity
                for symbol, position in positions.items()
            ),
            Decimal("0"),
        )
    )
    unrealized = _money(
        sum(
            (
                (pnl.mark_prices_krw[symbol] - position.average_cost_krw)
                * position.quantity
                for symbol, position in positions.items()
            ),
            Decimal("0"),
        )
    )
    equity = _money(ledger.cash_balance_krw + market_value)
    net_pnl = _money(equity - ledger.starting_equity_krw)
    total_costs = _money(
        ledger.total_commission_krw
        + ledger.total_transaction_tax_krw
        + ledger.total_slippage_cost_krw
    )
    if pnl.position_market_value_krw != market_value or pnl.equity_krw != equity:
        _add(
            findings,
            InvariantCode.PNL_MISMATCH,
            detail="PnL market value or equity does not reconcile",
        )
    if pnl.unrealized_pnl_krw != unrealized:
        _add(
            findings,
            InvariantCode.UNREALIZED_PNL_MISMATCH,
            expected=unrealized,
            actual=pnl.unrealized_pnl_krw,
            detail="Unrealized PnL does not match marks and positions",
        )
    if pnl.realized_pnl_krw != ledger.realized_pnl_krw:
        _add(
            findings,
            InvariantCode.REALIZED_PNL_MISMATCH,
            expected=ledger.realized_pnl_krw,
            actual=pnl.realized_pnl_krw,
            detail="PnL realized value differs from ledger",
        )
    if (
        pnl.net_pnl_krw != net_pnl
        or pnl.gross_pnl_before_costs_krw != _money(net_pnl + total_costs)
    ):
        _add(
            findings,
            InvariantCode.PNL_MISMATCH,
            detail="Net or gross-before-cost PnL does not reconcile",
        )


def _add(
    findings: list[InvariantFinding],
    code: InvariantCode,
    *,
    detail: str,
    entity_id=None,
    expected=None,
    actual=None,
) -> None:
    findings.append(
        InvariantFinding(
            code=code,
            entity_id=str(entity_id) if entity_id is not None else None,
            expected=str(expected) if expected is not None else None,
            actual=str(actual) if actual is not None else None,
            detail=detail,
        )
    )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)
