"""P6A paper-order, simulated-fill, ledger, and PnL schemas."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PAPER_LEDGER_SCHEMA_VERSION = "p6a.v1"


class PaperOrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class PaperOrderStatus(StrEnum):
    CREATED = "CREATED"
    ACTIVE = "ACTIVE"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


TERMINAL_PAPER_ORDER_STATUSES = {
    PaperOrderStatus.FILLED,
    PaperOrderStatus.CANCELLED,
    PaperOrderStatus.EXPIRED,
}


class PaperOrderLineage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    p5j_run_id: str = Field(min_length=1, max_length=160)
    p5j_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5j_lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5i_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    p5i_summary_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    strategy_id: str = Field(min_length=1, max_length=100)


class PaperMarketSnapshot(BaseModel):
    """Fixture/mock market input. It is never populated by a network adapter."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    as_of_date: date
    observed_at: datetime
    reference_price_krw: Decimal = Field(gt=0)
    available_quantity: int = Field(ge=0)
    network_calls: Literal[0] = 0
    source: Literal["fixture", "mock"] = "fixture"

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper market observed_at must be timezone-aware")
        return value


class PaperOrder(BaseModel):
    """Paper-only order record; no broker or real-account identifier is allowed."""

    model_config = ConfigDict(extra="forbid")

    paper_order_id: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    side: PaperOrderSide
    status: PaperOrderStatus = PaperOrderStatus.CREATED
    requested_quantity: int = Field(gt=0)
    filled_quantity: int = Field(default=0, ge=0)
    remaining_quantity: int = Field(ge=0)
    reference_price_krw: Decimal = Field(gt=0)
    average_fill_price_krw: Decimal | None = Field(default=None, gt=0)
    gross_filled_notional_krw: Decimal = Field(default=Decimal("0"), ge=0)
    commission_krw: Decimal = Field(default=Decimal("0"), ge=0)
    transaction_tax_krw: Decimal = Field(default=Decimal("0"), ge=0)
    slippage_cost_krw: Decimal = Field(default=Decimal("0"), ge=0)
    net_cash_flow_krw: Decimal = Decimal("0")
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    lineage: PaperOrderLineage
    reason_codes: list[str] = Field(default_factory=list)
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("created_at", "updated_at", "expires_at")
    @classmethod
    def validate_timestamps(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper order timestamps must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_order_state(self) -> "PaperOrder":
        if self.filled_quantity + self.remaining_quantity != self.requested_quantity:
            raise ValueError("Paper order quantities do not reconcile")
        if self.status in {PaperOrderStatus.CREATED, PaperOrderStatus.ACTIVE}:
            if self.filled_quantity != 0:
                raise ValueError("Unfilled paper order state cannot have fills")
        if self.status is PaperOrderStatus.PARTIALLY_FILLED:
            if not 0 < self.filled_quantity < self.requested_quantity:
                raise ValueError("PARTIALLY_FILLED requires a partial quantity")
        if self.status is PaperOrderStatus.FILLED:
            if self.filled_quantity != self.requested_quantity or self.remaining_quantity != 0:
                raise ValueError("FILLED paper order must be complete")
        if self.filled_quantity:
            if self.average_fill_price_krw is None:
                raise ValueError("Filled paper order requires average fill price")
        elif self.average_fill_price_krw is not None:
            raise ValueError("Unfilled paper order cannot have average fill price")
        if self.updated_at < self.created_at or self.expires_at <= self.created_at:
            raise ValueError("Paper order timestamps are inconsistent")
        if self.side is PaperOrderSide.BUY and self.net_cash_flow_krw > 0:
            raise ValueError("BUY paper order cannot have positive net cash flow")
        if self.side is PaperOrderSide.SELL and self.net_cash_flow_krw < 0:
            raise ValueError("SELL paper order cannot have negative net cash flow")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class SimulatedFill(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    simulated_fill_id: str = Field(pattern=r"^SF-[0-9a-f]{24}$")
    paper_order_id: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    fill_sequence: int = Field(ge=1)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: PaperOrderSide
    quantity: int = Field(gt=0)
    reference_price_krw: Decimal = Field(gt=0)
    execution_price_krw: Decimal = Field(gt=0)
    gross_notional_krw: Decimal = Field(gt=0)
    commission_krw: Decimal = Field(ge=0)
    transaction_tax_krw: Decimal = Field(ge=0)
    slippage_cost_krw: Decimal = Field(ge=0)
    net_cash_impact_krw: Decimal
    filled_at: datetime
    market_input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0

    @field_validator("filled_at")
    @classmethod
    def validate_filled_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Simulated fill timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_cash_direction(self) -> "SimulatedFill":
        if self.side is PaperOrderSide.BUY and self.net_cash_impact_krw >= 0:
            raise ValueError("BUY simulated fill must reduce cash")
        if self.side is PaperOrderSide.SELL and self.net_cash_impact_krw <= 0:
            raise ValueError("SELL simulated fill must increase cash")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class PaperPosition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    quantity: int = Field(ge=0)
    average_cost_krw: Decimal = Field(ge=0)
    mark_price_krw: Decimal = Field(ge=0)
    market_value_krw: Decimal = Field(ge=0)
    updated_at: datetime

    @field_validator("updated_at")
    @classmethod
    def validate_updated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper position updated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_position(self) -> "PaperPosition":
        if self.quantity == 0 and (self.average_cost_krw or self.market_value_krw):
            raise ValueError("Flat paper position must have zero cost and value")
        if self.quantity > 0 and self.average_cost_krw <= 0:
            raise ValueError("Open paper position requires positive average cost")
        expected_market_value = (self.mark_price_krw * self.quantity).quantize(
            Decimal("0.01")
        )
        if self.market_value_krw != expected_market_value:
            raise ValueError("Paper position market value does not reconcile")
        return self


class PaperLedgerSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    schema_version: str = PAPER_LEDGER_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    updated_at: datetime
    starting_cash_krw: Decimal = Field(ge=0)
    starting_equity_krw: Decimal = Field(ge=0)
    cash_balance_krw: Decimal = Field(ge=0)
    opening_positions: list[PaperPosition]
    orders: list[PaperOrder]
    fills: list[SimulatedFill]
    positions: list[PaperPosition]
    realized_pnl_krw: Decimal
    total_commission_krw: Decimal = Field(ge=0)
    total_transaction_tax_krw: Decimal = Field(ge=0)
    total_slippage_cost_krw: Decimal = Field(ge=0)
    lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False

    @field_validator("created_at", "updated_at")
    @classmethod
    def validate_timestamps(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper ledger timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_ledger(self) -> "PaperLedgerSnapshot":
        if self.updated_at < self.created_at:
            raise ValueError("Paper ledger updated_at precedes created_at")
        order_ids = [order.paper_order_id for order in self.orders]
        fill_ids = [fill.simulated_fill_id for fill in self.fills]
        opening_symbols = [position.symbol for position in self.opening_positions]
        if len(opening_symbols) != len(set(opening_symbols)):
            raise ValueError("Paper ledger opening position symbols must be unique")
        if len(order_ids) != len(set(order_ids)) or len(fill_ids) != len(set(fill_ids)):
            raise ValueError("Paper ledger IDs must be unique")
        if any(fill.paper_order_id not in set(order_ids) for fill in self.fills):
            raise ValueError("Simulated fill references an unknown paper order")
        if calculate_paper_ledger_output_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper ledger output fingerprint mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class PaperPnLSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    snapshot_id: str = Field(pattern=r"^PNL-[0-9a-f]{24}$")
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    as_of_date: date
    created_at: datetime
    cash_balance_krw: Decimal = Field(ge=0)
    position_market_value_krw: Decimal = Field(ge=0)
    equity_krw: Decimal = Field(ge=0)
    realized_pnl_krw: Decimal
    unrealized_pnl_krw: Decimal
    net_pnl_krw: Decimal
    gross_pnl_before_costs_krw: Decimal
    total_commission_krw: Decimal = Field(ge=0)
    total_transaction_tax_krw: Decimal = Field(ge=0)
    total_slippage_cost_krw: Decimal = Field(ge=0)
    mark_prices_krw: dict[str, Decimal]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper PnL created_at must be timezone-aware")
        return value

    @field_validator("mark_prices_krw")
    @classmethod
    def validate_marks(cls, value: dict[str, Decimal]) -> dict[str, Decimal]:
        normalized: dict[str, Decimal] = {}
        for symbol, mark in value.items():
            if not re.fullmatch(r"\d{6}", symbol) or mark <= 0:
                raise ValueError("Paper PnL marks must contain positive symbol prices")
            normalized[symbol] = mark
        return dict(sorted(normalized.items()))

    @model_validator(mode="after")
    def validate_output_fingerprint(self) -> "PaperPnLSnapshot":
        if calculate_paper_pnl_output_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper PnL output fingerprint mismatch")
        if self.snapshot_id != "PNL-" + self.output_fingerprint[:24]:
            raise ValueError("Paper PnL snapshot ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


_FORBIDDEN_LEDGER_KEY_RE = re.compile(
    r"(?:^broker[_-]?order[_-]?id$|^client[_-]?order[_-]?id$|"
    r"^account[_-]?(?:no|number)$|hashkey|^tr[_-]?id$|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|bot[_-]?token|secret|"
    r"raw[_-]?(?:broker|kis|qwen|glm|openrouter|response|payload|data))",
    re.IGNORECASE,
)


def assert_paper_ledger_safe(value: Any, *, path: str = "root") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if _FORBIDDEN_LEDGER_KEY_RE.search(key_text):
                raise ValueError(f"Forbidden paper-ledger field at {path}.{key_text}")
            assert_paper_ledger_safe(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_paper_ledger_safe(item, path=f"{path}[{index}]")


def paper_fingerprint(value: Any) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    payload = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def calculate_paper_ledger_output_fingerprint(ledger: PaperLedgerSnapshot) -> str:
    return paper_fingerprint(
        {
            "ledger_id": ledger.ledger_id,
            "as_of_date": ledger.as_of_date.isoformat(),
            "starting_cash_krw": str(ledger.starting_cash_krw),
            "starting_equity_krw": str(ledger.starting_equity_krw),
            "cash_balance_krw": str(ledger.cash_balance_krw),
            "opening_positions": [
                position.model_dump(mode="json")
                for position in ledger.opening_positions
            ],
            "orders": [order.model_dump(mode="json") for order in ledger.orders],
            "fills": [fill.model_dump(mode="json") for fill in ledger.fills],
            "positions": [
                position.model_dump(mode="json") for position in ledger.positions
            ],
            "realized_pnl_krw": str(ledger.realized_pnl_krw),
            "total_commission_krw": str(ledger.total_commission_krw),
            "total_transaction_tax_krw": str(ledger.total_transaction_tax_krw),
            "total_slippage_cost_krw": str(ledger.total_slippage_cost_krw),
            "lineage_fingerprint": ledger.lineage_fingerprint,
        }
    )


def calculate_paper_pnl_output_fingerprint(pnl: PaperPnLSnapshot) -> str:
    return paper_fingerprint(
        {
            "ledger_output_fingerprint": pnl.ledger_output_fingerprint,
            "marks": {key: str(value) for key, value in pnl.mark_prices_krw.items()},
            "cash_balance_krw": str(pnl.cash_balance_krw),
            "position_market_value_krw": str(pnl.position_market_value_krw),
            "equity_krw": str(pnl.equity_krw),
            "realized_pnl_krw": str(pnl.realized_pnl_krw),
            "unrealized_pnl_krw": str(pnl.unrealized_pnl_krw),
            "net_pnl_krw": str(pnl.net_pnl_krw),
            "gross_pnl_before_costs_krw": str(pnl.gross_pnl_before_costs_krw),
        }
    )
