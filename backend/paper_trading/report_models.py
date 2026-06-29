"""P6D paper-trading daily report and performance evidence schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import assert_paper_ledger_safe, paper_fingerprint


PAPER_REPORT_SCHEMA_VERSION = "p6d.v1"


class PaperPerformanceMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    opening_cash_krw: Decimal = Field(ge=0)
    closing_cash_krw: Decimal = Field(ge=0)
    opening_position_value_krw: Decimal = Field(ge=0)
    closing_position_value_krw: Decimal = Field(ge=0)
    opening_equity_krw: Decimal = Field(gt=0)
    closing_equity_krw: Decimal = Field(ge=0)
    realized_pnl_krw: Decimal
    unrealized_pnl_krw: Decimal
    net_pnl_krw: Decimal
    gross_pnl_before_costs_krw: Decimal
    total_return_rate: Decimal
    drawdown_rate: Decimal = Field(ge=0, le=1)
    gross_traded_notional_krw: Decimal = Field(ge=0)
    turnover_rate: Decimal = Field(ge=0)
    commission_krw: Decimal = Field(ge=0)
    transaction_tax_krw: Decimal = Field(ge=0)
    slippage_cost_krw: Decimal = Field(ge=0)
    total_cost_krw: Decimal = Field(ge=0)
    order_count: int = Field(ge=0)
    filled_order_count: int = Field(ge=0)
    partially_filled_order_count: int = Field(ge=0)
    cancelled_order_count: int = Field(ge=0)
    expired_order_count: int = Field(ge=0)
    requested_quantity: int = Field(ge=0)
    filled_quantity: int = Field(ge=0)
    fill_ratio: Decimal = Field(ge=0, le=1)
    cancel_expire_ratio: Decimal = Field(ge=0, le=1)
    risk_guard_block_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_metrics(self) -> "PaperPerformanceMetrics":
        if self.opening_cash_krw + self.opening_position_value_krw != self.opening_equity_krw:
            raise ValueError("Paper report opening equity does not reconcile")
        if self.closing_cash_krw + self.closing_position_value_krw != self.closing_equity_krw:
            raise ValueError("Paper report closing equity does not reconcile")
        if self.closing_equity_krw - self.opening_equity_krw != self.net_pnl_krw:
            raise ValueError("Paper report net PnL does not reconcile")
        if (
            self.commission_krw
            + self.transaction_tax_krw
            + self.slippage_cost_krw
            != self.total_cost_krw
        ):
            raise ValueError("Paper report total cost does not reconcile")
        if self.gross_pnl_before_costs_krw != self.net_pnl_krw + self.total_cost_krw:
            raise ValueError("Paper report gross PnL does not reconcile")
        if self.filled_quantity > self.requested_quantity:
            raise ValueError("Paper report filled quantity exceeds requested quantity")
        classified = (
            self.filled_order_count
            + self.partially_filled_order_count
            + self.cancelled_order_count
            + self.expired_order_count
        )
        if classified > self.order_count:
            raise ValueError("Paper report order status counts exceed total orders")
        return self


class PaperDailyReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    report_id: str = Field(pattern=r"^PDR-[0-9a-f]{24}$")
    schema_version: str = PAPER_REPORT_SCHEMA_VERSION
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    as_of_date: date
    generated_at: datetime
    session_started_at: datetime
    session_ended_at: datetime
    status: Literal["PASS"] = "PASS"
    metrics: PaperPerformanceMetrics
    reconciliation_status: Literal["PASS"] = "PASS"
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    pnl_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_replay_id: str = Field(pattern=r"^PSP-[0-9a-f]{24}$")
    session_replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False

    @field_validator("generated_at", "session_started_at", "session_ended_at")
    @classmethod
    def validate_timestamps(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper report timestamps must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_report(self) -> "PaperDailyReport":
        if self.session_ended_at < self.session_started_at:
            raise ValueError("Paper report session end precedes start")
        required = {
            "P6B_RECONCILIATION_PASS",
            "P6C_SESSION_REPLAY_PASS",
            "P6D_DAILY_REPORT_PASS",
        }
        if not required <= set(self.reason_codes):
            raise ValueError("Paper report is missing required evidence reasons")
        if paper_daily_report_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper daily report fingerprint mismatch")
        if self.report_id != "PDR-" + self.output_fingerprint[:24]:
            raise ValueError("Paper daily report ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def paper_daily_report_fingerprint(
    report: PaperDailyReport | dict[str, Any],
) -> str:
    source = (
        report.model_dump(mode="json")
        if isinstance(report, BaseModel)
        else dict(report)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_REPORT_SCHEMA_VERSION)
    for key in ("report_id", "output_fingerprint", "generated_at"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
