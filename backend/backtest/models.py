"""Typed evidence models for the fixture-only P8H backtest boundary."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint


BACKTEST_SCHEMA_VERSION = "p8h.v1"


class RebalanceFrequency(StrEnum):
    DAILY = "DAILY"
    WEEKLY = "WEEKLY"
    MONTHLY = "MONTHLY"


class ExecutionPrice(StrEnum):
    OPEN_NEXT = "OPEN_NEXT"
    CLOSE_NEXT = "CLOSE_NEXT"


class TradeSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class TradeReason(StrEnum):
    REBALANCE = "REBALANCE"
    EXIT_STOP_LOSS = "EXIT_STOP_LOSS"
    EXIT_TRAILING_STOP = "EXIT_TRAILING_STOP"
    EXIT_TAKE_PROFIT = "EXIT_TAKE_PROFIT"
    EXIT_MAX_HOLDING = "EXIT_MAX_HOLDING"
    EXIT_SCORE_DECAY = "EXIT_SCORE_DECAY"
    EXIT_REGIME_CRISIS = "EXIT_REGIME_CRISIS"
    EXIT_KILL_SWITCH = "EXIT_KILL_SWITCH"


class BacktestStatus(StrEnum):
    COMPLETED = "COMPLETED"
    FAIL = "FAIL"


class BacktestConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    backtest_id: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date
    initial_cash_krw: Decimal = Field(gt=0)
    rebalance_frequency: RebalanceFrequency
    execution_price: ExecutionPrice
    commission_bps: Decimal = Field(ge=0, le=10000)
    tax_bps: Decimal = Field(ge=0, le=10000)
    slippage_bps: Decimal = Field(ge=0, le=10000)
    max_position_count: int = Field(gt=0)
    target_weight_cap: Decimal = Field(gt=0, le=1)
    factor_policy_version: str = Field(min_length=1, max_length=120)
    exit_policy_version: str = Field(min_length=1, max_length=120)
    fixture_scenario: str = Field(default="BASIC", pattern=r"^[A-Z_]+$")
    stop_loss_pct: Decimal = Field(default=Decimal("-0.08"), ge=-1, lt=0)
    take_profit_pct: Decimal = Field(default=Decimal("0.25"), gt=0)
    trailing_stop_pct: Decimal = Field(default=Decimal("-0.10"), ge=-1, lt=0)
    max_holding_days: int = Field(default=30, gt=0)
    score_decay_exit_threshold: Decimal = Field(default=Decimal("0.40"), ge=0)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_config(self) -> "BacktestConfig":
        if self.end_date < self.start_date:
            raise ValueError("end_date must not precede start_date")
        fingerprint = backtest_config_fingerprint(self)
        if self.output_fingerprint is not None and self.output_fingerprint != fingerprint:
            raise ValueError("backtest config fingerprint mismatch")
        return self


class DailyBar(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    date: date
    symbol: str = Field(pattern=r"^\d{6}$")
    open_krw: Decimal = Field(gt=0)
    high_krw: Decimal = Field(gt=0)
    low_krw: Decimal = Field(gt=0)
    close_krw: Decimal = Field(gt=0)
    volume: int = Field(ge=0)
    market_cap: Decimal | None = Field(default=None, gt=0)
    factor_score: Decimal | None = None
    sector: str | None = Field(default=None, max_length=80)
    market_regime: str | None = Field(default=None, max_length=40)

    @field_validator("market_regime")
    @classmethod
    def normalize_regime(cls, value: str | None) -> str | None:
        return value.strip().upper() if value and value.strip() else None

    @model_validator(mode="after")
    def validate_ohlc(self) -> "DailyBar":
        if self.high_krw < max(self.open_krw, self.close_krw, self.low_krw):
            raise ValueError("high_krw is inconsistent with OHLC")
        if self.low_krw > min(self.open_krw, self.close_krw, self.high_krw):
            raise ValueError("low_krw is inconsistent with OHLC")
        return self


class TradeRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trade_id: str = Field(pattern=r"^BT-[0-9a-f]{24}$")
    date: date
    symbol: str = Field(pattern=r"^\d{6}$")
    side: TradeSide
    quantity: int = Field(gt=0)
    execution_price_krw: Decimal = Field(gt=0)
    gross_notional_krw: Decimal = Field(gt=0)
    commission_krw: Decimal = Field(ge=0)
    tax_krw: Decimal = Field(ge=0)
    slippage_krw: Decimal = Field(ge=0)
    net_cash_delta_krw: Decimal
    reason: TradeReason
    realized_pnl_krw: Decimal | None = None
    submitted: Literal[False] = False


class HoldingSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    quantity: int = Field(gt=0)
    avg_price_krw: Decimal = Field(gt=0)
    close_price_krw: Decimal = Field(gt=0)
    market_value_krw: Decimal = Field(gt=0)
    peak_price_krw: Decimal = Field(gt=0)
    entry_date: date
    entry_factor_score: Decimal


class DailyLedgerSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    date: date
    cash_krw: Decimal = Field(ge=0)
    position_value_krw: Decimal = Field(ge=0)
    total_equity_krw: Decimal = Field(ge=0)
    daily_return: Decimal
    drawdown: Decimal = Field(le=0)
    holdings: list[HoldingSnapshot]
    trades: list[TradeRecord]
    no_trade_reason: str | None = None


class MonthlyReturn(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    return_pct: Decimal


class BacktestResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    backtest_id: str
    schema_version: str = BACKTEST_SCHEMA_VERSION
    status: BacktestStatus
    config_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    data_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    trade_count: int = Field(ge=0)
    start_equity_krw: Decimal = Field(ge=0)
    end_equity_krw: Decimal = Field(ge=0)
    total_return_pct: Decimal
    cagr: Decimal
    volatility: Decimal = Field(ge=0)
    sharpe: Decimal
    sortino: Decimal
    max_drawdown: Decimal = Field(le=0)
    win_rate: Decimal = Field(ge=0, le=1)
    avg_profit_loss_ratio: Decimal = Field(ge=0)
    turnover: Decimal = Field(ge=0)
    factor_ic: Decimal
    monthly_returns: list[MonthlyReturn]
    top_trades: list[TradeRecord]
    exit_reason_distribution: dict[str, int]
    daily_ledger: list[DailyLedgerSnapshot]
    reason_codes: list[str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False

    @model_validator(mode="after")
    def validate_result(self) -> "BacktestResult":
        if self.trade_count != sum(len(day.trades) for day in self.daily_ledger):
            raise ValueError("trade_count does not match ledger")
        if backtest_result_fingerprint(self) != self.output_fingerprint:
            raise ValueError("backtest result fingerprint mismatch")
        return self


_FORBIDDEN_KEY_RE = re.compile(
    r"(^|_)(raw|raw_payload|account|account_no|token|secret|api_key|hashkey|tr_id|broker_order_id)(_|$)",
    re.IGNORECASE,
)
_FALSE_ONLY_FIELDS = {
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
}


def assert_backtest_safe(value: Any, *, path: str = "root") -> None:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="python")
    if isinstance(value, dict):
        for key, nested in value.items():
            if str(key) in _FALSE_ONLY_FIELDS:
                if nested is not False:
                    raise ValueError(f"unsafe true-only execution field at {path}.{key}")
                continue
            if _FORBIDDEN_KEY_RE.search(str(key)):
                raise ValueError(f"unsafe backtest field at {path}.{key}")
            assert_backtest_safe(nested, path=f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, nested in enumerate(value):
            assert_backtest_safe(nested, path=f"{path}[{index}]")


def backtest_config_fingerprint(config: BacktestConfig | dict[str, Any]) -> str:
    payload = config.model_dump(mode="json") if isinstance(config, BaseModel) else dict(config)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def backtest_result_fingerprint(result: BacktestResult | dict[str, Any]) -> str:
    payload = result.model_dump(mode="python") if isinstance(result, BaseModel) else dict(result)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(nested) for key, nested in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, StrEnum):
        return value.value
    return value
