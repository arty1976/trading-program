"""P7B virtual order simulation models (paper/simulated ledger only).

P7B converts an eligible-but-BLOCKED P7A boundary decision into a *simulated*
fill against the P6A cost/fill model and emits ledger-compatible evidence.  It
never submits an order and never contacts an order/hashkey/signing/cash-order/
OMS endpoint.  Only simulated_order_id / simulated_fill_id / paper_session_id
identifiers are used; no broker id, account number, token, secret, hashkey,
tr_id, or raw payload is stored.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    PaperOrderSide,
    assert_paper_ledger_safe,
    paper_fingerprint,
)


KIS_VIRTUAL_ORDER_SIMULATION_SCHEMA_VERSION = "p7b.v1"


class SimulationFillMode(StrEnum):
    FULL = "FULL"
    PARTIAL = "PARTIAL"
    CANCEL = "CANCEL"
    EXPIRE = "EXPIRE"


class SimulatedOrderStatus(StrEnum):
    FILLED = "FILLED"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


_FILLED_STATUSES = {SimulatedOrderStatus.FILLED, SimulatedOrderStatus.PARTIALLY_FILLED}


class SimulatedFillSummary(BaseModel):
    """Redacted per-fill evidence (no broker identifiers)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    simulated_fill_id: str = Field(pattern=r"^SF-[0-9a-f]{24}$")
    fill_sequence: int = Field(ge=1)
    quantity: int = Field(gt=0)
    execution_price_krw: Decimal = Field(gt=0)
    gross_notional_krw: Decimal = Field(gt=0)
    commission_krw: Decimal = Field(ge=0)
    transaction_tax_krw: Decimal = Field(ge=0)
    slippage_cost_krw: Decimal = Field(ge=0)
    net_cash_impact_krw: Decimal


class LedgerDeltaEvidence(BaseModel):
    """Ledger-compatible cash/position delta from the simulated fills."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: str = Field(pattern=r"^\d{6}$")
    side: PaperOrderSide
    filled_quantity: int = Field(ge=0)
    position_delta_quantity: int
    cash_impact_krw: Decimal
    gross_notional_krw: Decimal = Field(ge=0)
    total_cost_krw: Decimal = Field(ge=0)
    ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class KisVirtualOrderSimulationResult(BaseModel):
    """Safe evidence of one paper/simulated virtual-order fill."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    simulation_id: str = Field(pattern=r"^VOS-[0-9a-f]{24}$")
    status: Literal["COMPLETED"] = "COMPLETED"
    schema_version: str = KIS_VIRTUAL_ORDER_SIMULATION_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    boundary_decision_id: str = Field(pattern=r"^VOB-[0-9a-f]{24}$")
    intent_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    simulated_order_id: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    symbol: str = Field(pattern=r"^\d{6}$")
    side: PaperOrderSide
    fill_mode: SimulationFillMode
    order_status: SimulatedOrderStatus
    requested_quantity: int = Field(gt=0)
    limit_price_krw: Decimal = Field(gt=0)
    filled_quantity: int = Field(ge=0)
    remaining_quantity: int = Field(ge=0)
    fills: list[SimulatedFillSummary] = Field(default_factory=list)
    ledger: LedgerDeltaEvidence
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    created_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_simulation(self) -> "KisVirtualOrderSimulationResult":
        if self.filled_quantity + self.remaining_quantity != self.requested_quantity:
            raise ValueError("Simulation quantities do not reconcile")
        if self.order_status is SimulatedOrderStatus.FILLED:
            if self.filled_quantity != self.requested_quantity or self.remaining_quantity != 0:
                raise ValueError("FILLED simulation must be complete")
            if not self.fills:
                raise ValueError("FILLED simulation requires fills")
        elif self.order_status is SimulatedOrderStatus.PARTIALLY_FILLED:
            if not 0 < self.filled_quantity < self.requested_quantity:
                raise ValueError("PARTIALLY_FILLED simulation requires a partial quantity")
            if not self.fills:
                raise ValueError("PARTIALLY_FILLED simulation requires fills")
        else:  # CANCELLED / EXPIRED
            if self.filled_quantity != 0 or self.remaining_quantity != self.requested_quantity:
                raise ValueError("CANCELLED/EXPIRED simulation cannot have fills")
            if self.fills:
                raise ValueError("CANCELLED/EXPIRED simulation cannot carry fills")
        if not _mode_matches_status(self.fill_mode, self.order_status):
            raise ValueError("fill_mode does not match order_status")
        if self.ledger.filled_quantity != self.filled_quantity:
            raise ValueError("Ledger evidence filled quantity mismatch")
        if self.replay_fingerprint != self.ledger.ledger_fingerprint:
            raise ValueError("Simulation replay fingerprint mismatch")
        if kis_virtual_order_simulation_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Simulation fingerprint mismatch")
        if self.simulation_id != "VOS-" + self.output_fingerprint[:24]:
            raise ValueError("Simulation ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def _mode_matches_status(mode: SimulationFillMode, status: SimulatedOrderStatus) -> bool:
    if mode is SimulationFillMode.FULL:
        return status is SimulatedOrderStatus.FILLED
    if mode is SimulationFillMode.PARTIAL:
        return status is SimulatedOrderStatus.PARTIALLY_FILLED
    if mode is SimulationFillMode.CANCEL:
        return status is SimulatedOrderStatus.CANCELLED
    return status is SimulatedOrderStatus.EXPIRED


def kis_virtual_order_simulation_fingerprint(
    result: KisVirtualOrderSimulationResult | dict[str, Any],
) -> str:
    payload = _payload(result)
    payload.setdefault("schema_version", KIS_VIRTUAL_ORDER_SIMULATION_SCHEMA_VERSION)
    payload.pop("simulation_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("created_at", None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="json") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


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
