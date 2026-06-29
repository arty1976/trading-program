"""Deterministic reconstruction and fingerprint audit for P6A ledgers."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal

from backend.paper_trading.invariant_checks import replay_financial_state
from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperOrder,
    PaperPnLSnapshot,
    PaperPosition,
    calculate_paper_ledger_output_fingerprint,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine
from backend.paper_trading.reconciliation_models import (
    InvariantCode,
    ReconciliationStatus,
    ReplayAudit,
    replay_audit_fingerprint,
)


class PaperReplayError(RuntimeError):
    """Raised when deterministic ledger reconstruction cannot be completed."""


class PaperLedgerReplayAuditor:
    def replay_ledger(self, ledger: PaperLedgerSnapshot) -> PaperLedgerSnapshot:
        replayed_financials = replay_financial_state(ledger=ledger)
        fills_by_order: dict[str, list] = defaultdict(list)
        for fill in ledger.fills:
            fills_by_order[fill.paper_order_id].append(fill)

        replayed_orders: list[PaperOrder] = []
        for source in sorted(ledger.orders, key=lambda item: item.paper_order_id):
            fills = sorted(
                fills_by_order.get(source.paper_order_id, []),
                key=lambda item: item.fill_sequence,
            )
            filled_quantity = sum(fill.quantity for fill in fills)
            gross = sum(
                (fill.gross_notional_krw for fill in fills),
                Decimal("0"),
            )
            order = source.model_copy(
                update={
                    "filled_quantity": filled_quantity,
                    "remaining_quantity": source.requested_quantity - filled_quantity,
                    "average_fill_price_krw": (
                        gross / filled_quantity if filled_quantity else None
                    ),
                    "gross_filled_notional_krw": gross,
                    "commission_krw": sum(
                        (fill.commission_krw for fill in fills),
                        Decimal("0"),
                    ),
                    "transaction_tax_krw": sum(
                        (fill.transaction_tax_krw for fill in fills),
                        Decimal("0"),
                    ),
                    "slippage_cost_krw": sum(
                        (fill.slippage_cost_krw for fill in fills),
                        Decimal("0"),
                    ),
                    "net_cash_flow_krw": sum(
                        (fill.net_cash_impact_krw for fill in fills),
                        Decimal("0"),
                    ),
                }
            )
            replayed_orders.append(PaperOrder.model_validate(order.model_dump(mode="python")))

        source_positions = {position.symbol: position for position in ledger.positions}
        replayed_positions = [
            PaperPosition(
                symbol=symbol,
                quantity=position.quantity,
                average_cost_krw=position.average_cost_krw,
                mark_price_krw=position.mark_price_krw,
                market_value_krw=position.market_value_krw,
                updated_at=source_positions[symbol].updated_at,
            )
            for symbol, position in replayed_financials.positions.items()
        ]
        candidate = PaperLedgerSnapshot.model_construct(
            ledger_id=ledger.ledger_id,
            schema_version=ledger.schema_version,
            as_of_date=ledger.as_of_date,
            created_at=ledger.created_at,
            updated_at=ledger.updated_at,
            starting_cash_krw=ledger.starting_cash_krw,
            starting_equity_krw=ledger.starting_equity_krw,
            cash_balance_krw=replayed_financials.cash_balance_krw,
            opening_positions=[item.model_copy(deep=True) for item in ledger.opening_positions],
            orders=replayed_orders,
            fills=[item.model_copy(deep=True) for item in ledger.fills],
            positions=replayed_positions,
            realized_pnl_krw=replayed_financials.realized_pnl_krw,
            total_commission_krw=replayed_financials.total_commission_krw,
            total_transaction_tax_krw=replayed_financials.total_transaction_tax_krw,
            total_slippage_cost_krw=replayed_financials.total_slippage_cost_krw,
            lineage_fingerprint=ledger.lineage_fingerprint,
            output_fingerprint="0" * 64,
            network_calls=0,
            oms_submit_attempted=False,
        )
        fingerprint = calculate_paper_ledger_output_fingerprint(candidate)
        return PaperLedgerSnapshot.model_validate(
            candidate.model_copy(update={"output_fingerprint": fingerprint}).model_dump(
                mode="python"
            )
        )

    def audit(
        self,
        *,
        ledger: PaperLedgerSnapshot,
        pnl: PaperPnLSnapshot,
        now: datetime,
    ) -> ReplayAudit:
        reason_codes: list[InvariantCode] = []
        replay_ledger_fingerprint = "0" * 64
        replay_pnl_fingerprint = "0" * 64
        try:
            replayed_ledger = self.replay_ledger(ledger)
            replayed_pnl = PaperPnLEngine().calculate(
                ledger=replayed_ledger,
                now=pnl.created_at,
                mark_prices=pnl.mark_prices_krw,
            )
            replay_ledger_fingerprint = replayed_ledger.output_fingerprint
            replay_pnl_fingerprint = replayed_pnl.output_fingerprint
            if replay_ledger_fingerprint != ledger.output_fingerprint:
                reason_codes.append(InvariantCode.REPLAY_FINGERPRINT_MISMATCH)
            if replay_pnl_fingerprint != pnl.output_fingerprint:
                reason_codes.append(InvariantCode.REPLAY_FINGERPRINT_MISMATCH)
        except Exception:
            reason_codes.append(InvariantCode.REPLAY_BUILD_FAILED)

        reason_codes = sorted(set(reason_codes), key=lambda item: item.value)
        status = (
            ReconciliationStatus.PASS
            if not reason_codes
            else ReconciliationStatus.FAIL
        )
        payload = {
            "ledger_id": ledger.ledger_id,
            "status": status,
            "source_ledger_fingerprint": ledger.output_fingerprint,
            "replay_ledger_fingerprint": replay_ledger_fingerprint,
            "source_pnl_fingerprint": pnl.output_fingerprint,
            "replay_pnl_fingerprint": replay_pnl_fingerprint,
            "replay_event_count": len(ledger.orders) + len(ledger.fills),
            "reason_codes": reason_codes,
            "network_calls": 0,
            "oms_submit_attempted": False,
        }
        output_fingerprint = replay_audit_fingerprint(payload)
        return ReplayAudit(
            replay_id="RPL-" + output_fingerprint[:24],
            ledger_id=ledger.ledger_id,
            created_at=now,
            status=status,
            source_ledger_fingerprint=ledger.output_fingerprint,
            replay_ledger_fingerprint=replay_ledger_fingerprint,
            source_pnl_fingerprint=pnl.output_fingerprint,
            replay_pnl_fingerprint=replay_pnl_fingerprint,
            replay_event_count=len(ledger.orders) + len(ledger.fills),
            reason_codes=reason_codes,
            output_fingerprint=output_fingerprint,
        )
