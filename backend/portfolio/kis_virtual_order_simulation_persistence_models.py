"""P7C secret-safe persistence, reconciliation, and operator-review models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import assert_paper_ledger_safe, paper_fingerprint


KIS_VIRTUAL_ORDER_SIMULATION_PERSISTENCE_SCHEMA_VERSION = "p7c.v1"


class SimulationReconciliationStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class SimulationReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class SimulationReviewReadiness(StrEnum):
    READY = "READY"
    MISSING_REVIEW = "MISSING_REVIEW"
    REJECTED = "REJECTED"
    RECONCILIATION_FAILED = "RECONCILIATION_FAILED"
    UNSAFE = "UNSAFE"


class PersistedVirtualOrderSimulation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    simulation_result_id: str = Field(pattern=r"^VOS-[0-9a-f]{24}$")
    status: Literal["COMPLETED"] = "COMPLETED"
    boundary_decision_id: str = Field(pattern=r"^VOB-[0-9a-f]{24}$")
    simulated_order_id: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    simulated_fill_id: str | None = Field(default=None, pattern=r"^SF-[0-9a-f]{24}$")
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    symbol: str = Field(pattern=r"^\d{6}$")
    side: Literal["BUY", "SELL"]
    fill_mode: Literal["FULL", "PARTIAL", "CANCEL", "EXPIRE"]
    order_status: Literal["FILLED", "PARTIALLY_FILLED", "CANCELLED", "EXPIRED"]
    fill_status: Literal["FILLED", "PARTIALLY_FILLED"] | None = None
    quantity: int = Field(gt=0)
    filled_quantity: int = Field(ge=0)
    limit_price_krw: Decimal = Field(gt=0)
    fill_price_krw: Decimal | None = Field(default=None, gt=0)
    cash_impact_krw: Decimal
    position_delta_quantity: int
    cost_krw: Decimal = Field(ge=0)
    tax_krw: Decimal = Field(ge=0)
    slippage_krw: Decimal = Field(ge=0)
    ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def aware_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_run(self) -> "PersistedVirtualOrderSimulation":
        if self.filled_quantity > self.quantity:
            raise ValueError("filled quantity exceeds requested quantity")
        if self.ledger_fingerprint != self.replay_fingerprint:
            raise ValueError("ledger/replay fingerprint mismatch")
        if self.filled_quantity == 0:
            if self.simulated_fill_id is not None or self.fill_price_krw is not None:
                raise ValueError("unfilled simulation cannot carry fill evidence")
        elif self.simulated_fill_id is None or self.fill_price_krw is None:
            raise ValueError("filled simulation requires fill evidence")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class VirtualOrderSimulationReconciliation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    reconciliation_id: str = Field(pattern=r"^VOR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_SIMULATION_PERSISTENCE_SCHEMA_VERSION
    simulation_result_id: str = Field(pattern=r"^VOS-[0-9a-f]{24}$")
    status: SimulationReconciliationStatus
    cash_delta_expected_krw: Decimal
    cash_delta_actual_krw: Decimal
    position_delta_expected_quantity: int
    position_delta_actual_quantity: int
    ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(default_factory=list)
    created_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("created_at")
    @classmethod
    def aware_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_reconciliation(self) -> "VirtualOrderSimulationReconciliation":
        mismatch = (
            self.cash_delta_expected_krw != self.cash_delta_actual_krw
            or self.position_delta_expected_quantity
            != self.position_delta_actual_quantity
            or self.ledger_fingerprint != self.replay_fingerprint
            or self.reason_codes != ["RECONCILIATION_PASS"]
        )
        if (self.status is SimulationReconciliationStatus.FAIL) != mismatch:
            raise ValueError("reconciliation status does not match evidence")
        if self.status is SimulationReconciliationStatus.PASS and self.reason_codes != [
            "RECONCILIATION_PASS"
        ]:
            raise ValueError("PASS reconciliation requires RECONCILIATION_PASS")
        if simulation_reconciliation_fingerprint(self) != self.output_fingerprint:
            raise ValueError("reconciliation fingerprint mismatch")
        if self.reconciliation_id != "VOR-" + self.output_fingerprint[:24]:
            raise ValueError("reconciliation ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class VirtualOrderSimulationReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^VOV-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_SIMULATION_PERSISTENCE_SCHEMA_VERSION
    simulation_result_id: str = Field(pattern=r"^VOS-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: SimulationReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def aware_reviewed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_review(self) -> "VirtualOrderSimulationReview":
        if simulation_review_fingerprint(self) != self.output_fingerprint:
            raise ValueError("review fingerprint mismatch")
        if self.review_id != "VOV-" + self.output_fingerprint[:24]:
            raise ValueError("review ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class StoredVirtualOrderSimulation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    simulation: PersistedVirtualOrderSimulation
    reconciliations: list[VirtualOrderSimulationReconciliation] = Field(
        default_factory=list
    )
    reviews: list[VirtualOrderSimulationReview] = Field(default_factory=list)

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


class VirtualOrderSimulationPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    simulation_result_id: str = Field(pattern=r"^VOS-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_id: str = Field(pattern=r"^VOR-[0-9a-f]{24}$")
    stored: bool
    idempotent: bool


def simulation_reconciliation_fingerprint(
    value: VirtualOrderSimulationReconciliation | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault(
        "schema_version", KIS_VIRTUAL_ORDER_SIMULATION_PERSISTENCE_SCHEMA_VERSION
    )
    for key in ("reconciliation_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    for key in ("cash_delta_expected_krw", "cash_delta_actual_krw"):
        payload[key] = format(Decimal(str(payload[key])).normalize(), "f")
    return paper_fingerprint(payload)


def simulation_review_fingerprint(
    value: VirtualOrderSimulationReview | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault(
        "schema_version", KIS_VIRTUAL_ORDER_SIMULATION_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop("review_id", None)
    payload.pop("output_fingerprint", None)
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
