from decimal import Decimal

import pytest

from backend.paper_trading.cost_model import PaperCostModel, PaperCostPolicy
from backend.paper_trading.ledger_models import PaperOrderSide


def test_buy_cost_applies_adverse_slippage_and_commission_without_tax():
    cost = PaperCostModel().calculate(
        side=PaperOrderSide.BUY,
        quantity=10,
        reference_price_krw=Decimal("71000"),
    )

    assert cost.execution_price_krw == Decimal("71035.50")
    assert cost.gross_notional_krw == Decimal("710355.00")
    assert cost.commission_krw == Decimal("106.55")
    assert cost.transaction_tax_krw == 0
    assert cost.slippage_cost_krw == Decimal("355.00")
    assert cost.net_cash_impact_krw == Decimal("-710461.55")


def test_sell_cost_applies_adverse_slippage_commission_and_tax():
    cost = PaperCostModel().calculate(
        side=PaperOrderSide.SELL,
        quantity=10,
        reference_price_krw=Decimal("71000"),
    )

    assert cost.execution_price_krw == Decimal("70964.50")
    assert cost.transaction_tax_krw == Decimal("1277.36")
    assert cost.commission_krw == Decimal("106.45")
    assert cost.net_cash_impact_krw == Decimal("708261.19")


def test_zero_cost_policy_executes_at_reference_price():
    model = PaperCostModel(
        PaperCostPolicy(
            buy_commission_rate=Decimal("0"),
            sell_commission_rate=Decimal("0"),
            sell_transaction_tax_rate=Decimal("0"),
            slippage_bps=Decimal("0"),
        )
    )
    buy = model.calculate(side="BUY", quantity=2, reference_price_krw="10000")
    sell = model.calculate(side="SELL", quantity=2, reference_price_krw="10000")

    assert buy.execution_price_krw == Decimal("10000.00")
    assert buy.net_cash_impact_krw == Decimal("-20000.00")
    assert sell.net_cash_impact_krw == Decimal("20000.00")


def test_cost_calculation_is_deterministic():
    model = PaperCostModel()
    first = model.calculate(side="BUY", quantity=17, reference_price_krw="71234")
    second = model.calculate(side="BUY", quantity=17, reference_price_krw="71234")
    assert first == second


@pytest.mark.parametrize("quantity", [0, -1])
def test_cost_model_rejects_nonpositive_quantity(quantity):
    with pytest.raises(ValueError, match="quantity must be positive"):
        PaperCostModel().calculate(
            side="BUY",
            quantity=quantity,
            reference_price_krw="71000",
        )
