"""P7D deterministic multi-intent portfolio impact calculation."""

from __future__ import annotations

from collections import Counter, defaultdict
from decimal import Decimal

from backend.paper_trading.cost_model import PaperCostModel
from backend.paper_trading.ledger_models import PaperOrderSide
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatchImpact,
    VirtualOrderBatchItemImpact,
    VirtualOrderBatchPolicy,
    VirtualOrderBatchReasonCode,
    virtual_order_batch_impact_fingerprint,
)
from backend.portfolio.kis_virtual_order_models import VirtualOrderIntent, VirtualOrderSide
from backend.portfolio.models import PortfolioStateSnapshot, PortfolioStateStatus


def calculate_virtual_order_batch_impact(
    intents: list[VirtualOrderIntent],
    portfolio_state: PortfolioStateSnapshot,
    policy: VirtualOrderBatchPolicy,
) -> tuple[list[VirtualOrderBatchItemImpact], VirtualOrderBatchImpact]:
    reasons: set[str] = set()
    if portfolio_state.status is not PortfolioStateStatus.PASS:
        reasons.add(VirtualOrderBatchReasonCode.PORTFOLIO_STATE_NOT_PASS.value)

    refs = Counter(item.client_intent_ref for item in intents)
    if any(count > 1 for count in refs.values()):
        reasons.add(VirtualOrderBatchReasonCode.DUPLICATE_CLIENT_INTENT_REF.value)
    symbol_sides: dict[str, list[VirtualOrderSide]] = defaultdict(list)
    for intent in intents:
        symbol_sides[intent.symbol].append(intent.side)
    for sides in symbol_sides.values():
        if len(set(sides)) > 1:
            reasons.add(VirtualOrderBatchReasonCode.SAME_SYMBOL_SIDE_CONFLICT.value)
        elif len(sides) > 1:
            reasons.add(VirtualOrderBatchReasonCode.DUPLICATE_SYMBOL_SAME_SIDE.value)

    cost_model = PaperCostModel(policy.cost_policy)
    item_impacts: list[VirtualOrderBatchItemImpact] = []
    position_deltas: dict[str, int] = defaultdict(int)
    sell_quantities: dict[str, int] = defaultdict(int)
    sector_delta: dict[str, Decimal] = defaultdict(Decimal)
    theme_delta: dict[str, Decimal] = defaultdict(Decimal)
    batch_notional = Decimal("0")
    gross_buy = Decimal("0")
    gross_sell = Decimal("0")
    commission = Decimal("0")
    tax = Decimal("0")
    slippage = Decimal("0")
    net_cash = Decimal("0")
    buy_cash_required = Decimal("0")
    equity = portfolio_state.cash.total_equity_krw

    for intent in intents:
        position = portfolio_state.position_by_symbol.get(intent.symbol)
        classification = policy.symbol_classifications.get(intent.symbol)
        sector = position.sector if position else (classification.sector if classification else "")
        theme = position.theme if position else (classification.theme if classification else "")
        if not sector or not theme:
            reasons.add(VirtualOrderBatchReasonCode.EXPOSURE_CLASSIFICATION_MISSING.value)
            sector = sector or "UNCLASSIFIED"
            theme = theme or "UNCLASSIFIED"

        cost = cost_model.calculate(
            side=PaperOrderSide(intent.side.value),
            quantity=intent.quantity,
            reference_price_krw=intent.limit_price_krw,
        )
        direction = 1 if intent.side is VirtualOrderSide.BUY else -1
        item = VirtualOrderBatchItemImpact(
            client_intent_ref=intent.client_intent_ref,
            symbol=intent.symbol,
            side=intent.side.value,
            sector=sector,
            theme=theme,
            notional_krw=intent.intended_notional_krw,
            estimated_commission_krw=cost.commission_krw,
            estimated_tax_krw=cost.transaction_tax_krw,
            estimated_slippage_krw=cost.slippage_cost_krw,
            estimated_cash_impact_krw=cost.net_cash_impact_krw,
            position_delta_quantity=direction * intent.quantity,
        )
        item_impacts.append(item)
        position_deltas[intent.symbol] += item.position_delta_quantity
        batch_notional += intent.intended_notional_krw
        commission += cost.commission_krw
        tax += cost.transaction_tax_krw
        slippage += cost.slippage_cost_krw
        net_cash += cost.net_cash_impact_krw
        weight_delta = Decimal(direction) * intent.intended_notional_krw / equity
        sector_delta[sector] += weight_delta
        theme_delta[theme] += weight_delta
        if intent.side is VirtualOrderSide.BUY:
            gross_buy += intent.intended_notional_krw
            buy_cash_required += -cost.net_cash_impact_krw
        else:
            gross_sell += intent.intended_notional_krw
            sell_quantities[intent.symbol] += intent.quantity

    if buy_cash_required > portfolio_state.cash.available_cash_krw:
        reasons.add(VirtualOrderBatchReasonCode.INSUFFICIENT_BATCH_CASH.value)
    for symbol, quantity in sell_quantities.items():
        held = portfolio_state.position_by_symbol.get(symbol)
        if held is None or quantity > held.held_shares:
            reasons.add(
                VirtualOrderBatchReasonCode.AGGREGATE_SELL_EXCEEDS_HOLDINGS.value
            )
    if any(intent.symbol in portfolio_state.pending_symbols for intent in intents):
        reasons.add(VirtualOrderBatchReasonCode.PENDING_ORDER_CONFLICT.value)
    if batch_notional > policy.max_batch_notional_krw:
        reasons.add(VirtualOrderBatchReasonCode.MAX_BATCH_NOTIONAL_EXCEEDED.value)
    turnover = batch_notional / equity
    if turnover > policy.max_turnover_rate:
        reasons.add(VirtualOrderBatchReasonCode.MAX_TURNOVER_EXCEEDED.value)

    sectors = dict(portfolio_state.exposures.sector_weights)
    themes = dict(portfolio_state.exposures.theme_weights)
    for key, delta in sector_delta.items():
        sectors[key] = max(Decimal("0"), sectors.get(key, Decimal("0")) + delta)
    for key, delta in theme_delta.items():
        themes[key] = max(Decimal("0"), themes.get(key, Decimal("0")) + delta)
    if any(weight > policy.max_sector_weight for weight in sectors.values()):
        reasons.add(VirtualOrderBatchReasonCode.SECTOR_EXPOSURE_EXCEEDED.value)
    if any(weight > policy.max_theme_weight for weight in themes.values()):
        reasons.add(VirtualOrderBatchReasonCode.THEME_EXPOSURE_EXCEEDED.value)

    reason_codes = sorted(reasons) or [
        VirtualOrderBatchReasonCode.BATCH_IMPACT_PASS.value
    ]
    payload = {
        "batch_notional_krw": batch_notional,
        "gross_buy_notional_krw": gross_buy,
        "gross_sell_notional_krw": gross_sell,
        "estimated_commission_krw": commission,
        "estimated_tax_krw": tax,
        "estimated_slippage_krw": slippage,
        "net_cash_impact_krw": net_cash,
        "buy_cash_required_krw": buy_cash_required,
        "turnover_rate": turnover,
        "position_deltas": dict(sorted(position_deltas.items())),
        "projected_sector_weights": dict(sorted(sectors.items())),
        "projected_theme_weights": dict(sorted(themes.items())),
        "reason_codes": reason_codes,
    }
    fingerprint = virtual_order_batch_impact_fingerprint(payload)
    impact = VirtualOrderBatchImpact(
        impact_fingerprint=fingerprint,
        replay_fingerprint=fingerprint,
        **payload,
    )
    return item_impacts, impact
