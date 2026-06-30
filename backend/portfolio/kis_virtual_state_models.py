"""P6H KIS virtual read-only readout and smoke-result models.

These models describe the *redacted* read-only data taken from a KIS virtual
account (balance / cash / open orders) and the safe smoke-check evidence
emitted after converting it into a P5G portfolio state.  Nothing here holds a
raw broker payload, account number, token, hashkey, or tr_id; the
:func:`assert_portfolio_state_safe` scanner rejects them fail-closed.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.models import (
    PendingOrderSide,
    PortfolioStateStatus,
    assert_portfolio_state_safe,
)


KIS_VIRTUAL_READONLY_SCHEMA_VERSION = "p6h.v1"


class KisVirtualReadonlyStatus(StrEnum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    FAIL = "FAIL"


class KisVirtualSmokeMode(StrEnum):
    FIXTURE = "FIXTURE"
    REAL = "REAL"


class KisVirtualReadonlyReasonCode(StrEnum):
    KIS_VIRTUAL_READONLY_PASS = "KIS_VIRTUAL_READONLY_PASS"
    READINESS_NOT_PASS = "READINESS_NOT_PASS"
    SCHEMA_MISMATCH = "SCHEMA_MISMATCH"
    STALE_DATA = "STALE_DATA"
    MISSING_CASH = "MISSING_CASH"
    INVALID_POSITION = "INVALID_POSITION"
    PENDING_ORDER_MISMATCH = "PENDING_ORDER_MISMATCH"
    RAW_BROKER_PAYLOAD = "RAW_BROKER_PAYLOAD"
    SENSITIVE_FIELD_PRESENT = "SENSITIVE_FIELD_PRESENT"
    ENVIRONMENT_NOT_VIRTUAL = "ENVIRONMENT_NOT_VIRTUAL"
    NETWORK_FORBIDDEN = "NETWORK_FORBIDDEN"
    ORDER_ENDPOINT_FORBIDDEN = "ORDER_ENDPOINT_FORBIDDEN"
    REAL_SMOKE_NOT_CONFIRMED = "REAL_SMOKE_NOT_CONFIRMED"
    REAL_SMOKE_SOURCE_MISSING = "REAL_SMOKE_SOURCE_MISSING"
    REAL_SMOKE_FAILED = "REAL_SMOKE_FAILED"


class KisVirtualCashReadout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: Literal["KRW"] = "KRW"
    available_cash_krw: Decimal = Field(ge=0)
    settled_cash_krw: Decimal = Field(ge=0)
    total_cash_krw: Decimal = Field(ge=0)
    total_equity_krw: Decimal = Field(gt=0)

    @model_validator(mode="after")
    def validate_cash(self) -> "KisVirtualCashReadout":
        if self.available_cash_krw > self.total_cash_krw:
            raise ValueError("available_cash_krw cannot exceed total_cash_krw")
        if self.total_cash_krw > self.total_equity_krw:
            raise ValueError("total_cash_krw cannot exceed total_equity_krw")
        return self


class KisVirtualPositionReadout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    held_shares: int = Field(ge=0)
    market_value_krw: Decimal = Field(ge=0)
    sector: str = Field(default="UNCLASSIFIED", min_length=1, max_length=100)
    theme: str = Field(default="UNCLASSIFIED", min_length=1, max_length=100)

    @field_validator("sector", "theme")
    @classmethod
    def normalize_bucket(cls, value: str) -> str:
        return value.strip().upper() or "UNCLASSIFIED"

    @model_validator(mode="after")
    def validate_position(self) -> "KisVirtualPositionReadout":
        if self.held_shares == 0 and self.market_value_krw > 0:
            raise ValueError("zero held_shares cannot carry market value")
        if self.held_shares > 0 and self.market_value_krw <= 0:
            raise ValueError("positive held_shares require market_value_krw")
        return self


class KisVirtualPendingReadout(BaseModel):
    model_config = ConfigDict(extra="forbid")

    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: PendingOrderSide
    remaining_shares: int = Field(gt=0)
    status: Literal["PENDING", "PARTIAL"] = "PENDING"
    created_at: datetime
    valid_until: datetime | None = None

    @field_validator("created_at", "valid_until")
    @classmethod
    def validate_datetimes(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return value
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Pending readout datetimes must be timezone-aware")
        return value


class KisVirtualReadout(BaseModel):
    """Redacted, normalized read-only snapshot of a KIS virtual account."""

    model_config = ConfigDict(extra="forbid")

    environment: Literal["virtual"] = "virtual"
    as_of_date: date
    observed_at: datetime
    cash: KisVirtualCashReadout
    positions: list[KisVirtualPositionReadout] = Field(default_factory=list)
    pending_orders: list[KisVirtualPendingReadout] = Field(default_factory=list)
    source_query_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: int = Field(default=0, ge=0)

    @field_validator("observed_at")
    @classmethod
    def validate_observed_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")
        return value

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


class KisVirtualReadonlySmokeResult(BaseModel):
    """Operator-safe evidence of a KIS virtual read-only smoke check."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    result_id: str = Field(pattern=r"^KVS-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_READONLY_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    mode: KisVirtualSmokeMode
    status: KisVirtualReadonlyStatus
    readiness_pack_id: str = Field(pattern=r"^PEP-[0-9a-f]{24}$")
    readiness_decision_id: str = Field(pattern=r"^PVR-[0-9a-f]{24}$")
    as_of_date: date
    checked_at: datetime
    cash_present: bool
    position_count: int = Field(ge=0)
    pending_order_count: int = Field(ge=0)
    portfolio_state_status: PortfolioStateStatus | None = None
    portfolio_state_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    source_query_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(min_length=1)
    network_calls: int = Field(ge=0)
    oms_submit_attempted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("checked_at")
    @classmethod
    def validate_checked_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("checked_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("Smoke result requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_result(self) -> "KisVirtualReadonlySmokeResult":
        passed = self.status is KisVirtualReadonlyStatus.PASS
        if passed and "KIS_VIRTUAL_READONLY_PASS" not in self.reason_codes:
            raise ValueError("PASS smoke result requires KIS_VIRTUAL_READONLY_PASS")
        if not passed and "KIS_VIRTUAL_READONLY_PASS" in self.reason_codes:
            raise ValueError("Non-PASS smoke result cannot claim KIS_VIRTUAL_READONLY_PASS")
        if self.mode is KisVirtualSmokeMode.FIXTURE and self.network_calls != 0:
            raise ValueError("FIXTURE smoke must not record network calls")
        if self.mode is KisVirtualSmokeMode.REAL and self.status is KisVirtualReadonlyStatus.PASS:
            if self.portfolio_state_status is not None:
                raise ValueError("REAL smoke must not emit a portfolio state snapshot")
            if self.portfolio_state_fingerprint is not None:
                raise ValueError("REAL smoke must not emit a portfolio state fingerprint")
        if passed and self.mode is KisVirtualSmokeMode.FIXTURE:
            if self.portfolio_state_status is not PortfolioStateStatus.PASS:
                raise ValueError("PASS fixture smoke requires a PASS portfolio state")
            if self.portfolio_state_fingerprint is None:
                raise ValueError("PASS fixture smoke requires a portfolio state fingerprint")
            if not self.cash_present:
                raise ValueError("PASS fixture smoke requires cash to be present")
        if kis_virtual_readonly_result_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Smoke result fingerprint mismatch")
        if self.result_id != "KVS-" + self.output_fingerprint[:24]:
            raise ValueError("Smoke result ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_portfolio_state_safe(self.model_dump(mode="json"))


def kis_virtual_readonly_result_fingerprint(
    result: KisVirtualReadonlySmokeResult | dict[str, Any],
) -> str:
    payload = _payload(result)
    payload.setdefault("schema_version", KIS_VIRTUAL_READONLY_SCHEMA_VERSION)
    payload.pop("result_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("checked_at", None)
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
