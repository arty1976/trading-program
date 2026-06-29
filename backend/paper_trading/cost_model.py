"""Deterministic fixture cost, tax, and slippage model for P6A."""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.paper_trading.ledger_models import PaperOrderSide


MONEY_QUANTUM = Decimal("0.01")
PRICE_QUANTUM = Decimal("0.01")
BPS_DENOMINATOR = Decimal("10000")


class PaperCostPolicy(BaseModel):
    """Configurable simulation rates; these are not production broker tariffs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    buy_commission_rate: Decimal = Field(default=Decimal("0.00015"), ge=0, le=1)
    sell_commission_rate: Decimal = Field(default=Decimal("0.00015"), ge=0, le=1)
    sell_transaction_tax_rate: Decimal = Field(
        default=Decimal("0.0018"),
        ge=0,
        le=1,
    )
    slippage_bps: Decimal = Field(default=Decimal("5"), ge=0, le=10000)
    minimum_commission_krw: Decimal = Field(default=Decimal("0"), ge=0)


class PaperTradeCost(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    side: PaperOrderSide
    quantity: int = Field(gt=0)
    reference_price_krw: Decimal = Field(gt=0)
    execution_price_krw: Decimal = Field(gt=0)
    gross_notional_krw: Decimal = Field(gt=0)
    commission_krw: Decimal = Field(ge=0)
    transaction_tax_krw: Decimal = Field(ge=0)
    slippage_cost_krw: Decimal = Field(ge=0)
    net_cash_impact_krw: Decimal

    @model_validator(mode="after")
    def validate_cost_direction(self) -> "PaperTradeCost":
        if self.side is PaperOrderSide.BUY:
            if self.execution_price_krw < self.reference_price_krw:
                raise ValueError("BUY paper slippage cannot improve execution")
            if self.transaction_tax_krw != 0 or self.net_cash_impact_krw >= 0:
                raise ValueError("BUY paper costs have invalid cash direction")
        else:
            if self.execution_price_krw > self.reference_price_krw:
                raise ValueError("SELL paper slippage cannot improve execution")
            if self.net_cash_impact_krw <= 0:
                raise ValueError("SELL paper costs have invalid cash direction")
        return self


class PaperCostModel:
    def __init__(self, policy: PaperCostPolicy | None = None) -> None:
        self.policy = policy or PaperCostPolicy()

    def calculate(
        self,
        *,
        side: PaperOrderSide | str,
        quantity: int,
        reference_price_krw: Decimal | int | str,
    ) -> PaperTradeCost:
        side = PaperOrderSide(side)
        if quantity <= 0:
            raise ValueError("Paper fill quantity must be positive")
        reference_price = Decimal(str(reference_price_krw))
        if reference_price <= 0:
            raise ValueError("Paper reference price must be positive")

        direction = Decimal("1") if side is PaperOrderSide.BUY else Decimal("-1")
        slippage_rate = self.policy.slippage_bps / BPS_DENOMINATOR
        execution_price = _price(reference_price * (Decimal("1") + direction * slippage_rate))
        gross_notional = _money(execution_price * quantity)
        commission_rate = (
            self.policy.buy_commission_rate
            if side is PaperOrderSide.BUY
            else self.policy.sell_commission_rate
        )
        commission = max(
            _money(gross_notional * commission_rate),
            _money(self.policy.minimum_commission_krw),
        )
        transaction_tax = (
            Decimal("0")
            if side is PaperOrderSide.BUY
            else _money(gross_notional * self.policy.sell_transaction_tax_rate)
        )
        slippage_cost = _money(abs(execution_price - reference_price) * quantity)
        if side is PaperOrderSide.BUY:
            net_cash_impact = -(gross_notional + commission)
        else:
            net_cash_impact = gross_notional - commission - transaction_tax
        return PaperTradeCost(
            side=side,
            quantity=quantity,
            reference_price_krw=_price(reference_price),
            execution_price_krw=execution_price,
            gross_notional_krw=gross_notional,
            commission_krw=commission,
            transaction_tax_krw=transaction_tax,
            slippage_cost_krw=slippage_cost,
            net_cash_impact_krw=_money(net_cash_impact),
        )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def _price(value: Decimal) -> Decimal:
    return Decimal(value).quantize(PRICE_QUANTUM, rounding=ROUND_HALF_UP)
