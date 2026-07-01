"""P7D no-submit virtual-order batch and portfolio-impact evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.cost_model import PaperCostPolicy
from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryDecision,
    VirtualOrderIntent,
    assert_virtual_order_safe,
)
from backend.portfolio.models import PortfolioStatePolicy


KIS_VIRTUAL_ORDER_BATCH_SCHEMA_VERSION = "p7d.v1"


class VirtualOrderBatchSource(StrEnum):
    P7A_INTENTS = "P7A_INTENTS"
    P7C_APPROVED_SIMULATIONS = "P7C_APPROVED_SIMULATIONS"


class VirtualOrderBatchStatus(StrEnum):
    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"


class VirtualOrderBatchReadiness(StrEnum):
    READY_FOR_SIMULATION = "READY_FOR_SIMULATION"
    NOT_READY = "NOT_READY"


class VirtualOrderBatchReviewState(StrEnum):
    APPROVED = "APPROVED"
    MISSING = "MISSING"


class VirtualOrderBatchReasonCode(StrEnum):
    ORDER_SUBMISSION_DISABLED = "ORDER_SUBMISSION_DISABLED"
    BATCH_READY_FOR_SIMULATION = "BATCH_READY_FOR_SIMULATION"
    BATCH_IMPACT_PASS = "BATCH_IMPACT_PASS"
    ITEM_BOUNDARY_REJECTED = "ITEM_BOUNDARY_REJECTED"
    DUPLICATE_CLIENT_INTENT_REF = "DUPLICATE_CLIENT_INTENT_REF"
    DUPLICATE_SYMBOL_SAME_SIDE = "DUPLICATE_SYMBOL_SAME_SIDE"
    SAME_SYMBOL_SIDE_CONFLICT = "SAME_SYMBOL_SIDE_CONFLICT"
    INSUFFICIENT_BATCH_CASH = "INSUFFICIENT_BATCH_CASH"
    AGGREGATE_SELL_EXCEEDS_HOLDINGS = "AGGREGATE_SELL_EXCEEDS_HOLDINGS"
    PENDING_ORDER_CONFLICT = "PENDING_ORDER_CONFLICT"
    MAX_BATCH_NOTIONAL_EXCEEDED = "MAX_BATCH_NOTIONAL_EXCEEDED"
    MAX_TURNOVER_EXCEEDED = "MAX_TURNOVER_EXCEEDED"
    SECTOR_EXPOSURE_EXCEEDED = "SECTOR_EXPOSURE_EXCEEDED"
    THEME_EXPOSURE_EXCEEDED = "THEME_EXPOSURE_EXCEEDED"
    EXPOSURE_CLASSIFICATION_MISSING = "EXPOSURE_CLASSIFICATION_MISSING"
    PORTFOLIO_STATE_NOT_PASS = "PORTFOLIO_STATE_NOT_PASS"


class VirtualOrderSymbolClassification(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    sector: str = Field(min_length=1, max_length=100)
    theme: str = Field(min_length=1, max_length=100)

    @field_validator("sector", "theme")
    @classmethod
    def normalize_bucket(cls, value: str) -> str:
        return value.strip().upper()


class VirtualOrderBatchPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    portfolio_policy: PortfolioStatePolicy = Field(default_factory=PortfolioStatePolicy)
    cost_policy: PaperCostPolicy = Field(default_factory=PaperCostPolicy)
    max_batch_notional_krw: Decimal = Field(default=Decimal("20000000"), gt=0)
    max_turnover_rate: Decimal = Field(default=Decimal("0.20"), gt=0, le=1)
    max_sector_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    max_theme_weight: Decimal = Field(default=Decimal("0.30"), gt=0, le=1)
    duplicate_symbol_same_side_policy: Literal["REJECT"] = "REJECT"
    same_symbol_opposite_side_policy: Literal["REJECT_NO_NETTING"] = (
        "REJECT_NO_NETTING"
    )
    symbol_classifications: dict[str, VirtualOrderSymbolClassification] = Field(
        default_factory=dict
    )

    @field_validator("symbol_classifications")
    @classmethod
    def validate_symbols(
        cls, value: dict[str, VirtualOrderSymbolClassification]
    ) -> dict[str, VirtualOrderSymbolClassification]:
        if any(len(symbol) != 6 or not symbol.isdigit() for symbol in value):
            raise ValueError("classification symbols must be six digits")
        return dict(sorted(value.items()))


class VirtualOrderBatchItemImpact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    client_intent_ref: str
    symbol: str = Field(pattern=r"^\d{6}$")
    side: Literal["BUY", "SELL"]
    sector: str
    theme: str
    notional_krw: Decimal = Field(gt=0)
    estimated_commission_krw: Decimal = Field(ge=0)
    estimated_tax_krw: Decimal = Field(ge=0)
    estimated_slippage_krw: Decimal = Field(ge=0)
    estimated_cash_impact_krw: Decimal
    position_delta_quantity: int


class VirtualOrderBatchItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    intent: VirtualOrderIntent
    boundary_decision: VirtualOrderBoundaryDecision
    impact: VirtualOrderBatchItemImpact

    @model_validator(mode="after")
    def validate_lineage(self) -> "VirtualOrderBatchItem":
        if self.intent.client_intent_ref != self.boundary_decision.client_intent_ref:
            raise ValueError("intent/boundary client reference mismatch")
        if self.intent.symbol != self.impact.symbol:
            raise ValueError("intent/impact symbol mismatch")
        return self


class VirtualOrderBatchImpact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_notional_krw: Decimal = Field(ge=0)
    gross_buy_notional_krw: Decimal = Field(ge=0)
    gross_sell_notional_krw: Decimal = Field(ge=0)
    estimated_commission_krw: Decimal = Field(ge=0)
    estimated_tax_krw: Decimal = Field(ge=0)
    estimated_slippage_krw: Decimal = Field(ge=0)
    net_cash_impact_krw: Decimal
    buy_cash_required_krw: Decimal = Field(ge=0)
    turnover_rate: Decimal = Field(ge=0)
    position_deltas: dict[str, int]
    projected_sector_weights: dict[str, Decimal]
    projected_theme_weights: dict[str, Decimal]
    reason_codes: list[str]
    impact_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "VirtualOrderBatchImpact":
        if self.impact_fingerprint != self.replay_fingerprint:
            raise ValueError("batch impact replay fingerprint mismatch")
        if virtual_order_batch_impact_fingerprint(self) != self.impact_fingerprint:
            raise ValueError("batch impact fingerprint mismatch")
        return self


class VirtualOrderBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_ORDER_BATCH_SCHEMA_VERSION
    source: VirtualOrderBatchSource
    portfolio_snapshot_id: str = Field(min_length=1, max_length=120)
    portfolio_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    items: list[VirtualOrderBatchItem] = Field(min_length=1)
    policy: VirtualOrderBatchPolicy
    impact: VirtualOrderBatchImpact
    status: VirtualOrderBatchStatus
    readiness: VirtualOrderBatchReadiness
    reason_codes: list[str] = Field(min_length=1)
    operator_review_state: VirtualOrderBatchReviewState
    downstream_ready: bool
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    evaluated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("evaluated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("evaluated_at must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_batch(self) -> "VirtualOrderBatch":
        accepted = self.status is VirtualOrderBatchStatus.BLOCKED
        if accepted != (
            self.readiness is VirtualOrderBatchReadiness.READY_FOR_SIMULATION
        ):
            raise ValueError("batch status/readiness mismatch")
        if accepted and "ORDER_SUBMISSION_DISABLED" not in self.reason_codes:
            raise ValueError("accepted batch must retain no-submit boundary")
        expected_downstream = (
            accepted
            and self.operator_review_state is VirtualOrderBatchReviewState.APPROVED
        )
        if self.downstream_ready != expected_downstream:
            raise ValueError("downstream readiness/review mismatch")
        if virtual_order_batch_fingerprint(self) != self.output_fingerprint:
            raise ValueError("batch fingerprint mismatch")
        if self.batch_id != "VOBT-" + self.output_fingerprint[:24]:
            raise ValueError("batch ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


def virtual_order_batch_impact_fingerprint(
    value: VirtualOrderBatchImpact | dict[str, Any],
) -> str:
    payload = _jsonable(value.model_dump(mode="python") if isinstance(value, BaseModel) else value)
    payload.pop("impact_fingerprint", None)
    payload.pop("replay_fingerprint", None)
    return paper_fingerprint(payload)


def virtual_order_batch_fingerprint(
    value: VirtualOrderBatch | dict[str, Any],
) -> str:
    source = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    payload = _jsonable(source)
    payload.setdefault("schema_version", KIS_VIRTUAL_ORDER_BATCH_SCHEMA_VERSION)
    for key in ("batch_id", "output_fingerprint", "evaluated_at"):
        payload.pop(key, None)
    # Boundary decisions are content-addressed; their wall-clock timestamp is
    # excluded so identical inputs converge on one deterministic batch ID.
    for item in payload.get("items", []):
        item.get("boundary_decision", {}).pop("decided_at", None)
    return paper_fingerprint(payload)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
