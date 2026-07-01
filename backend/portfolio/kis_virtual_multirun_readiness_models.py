"""P7I multi-run paper promotion readiness evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
)


KIS_VIRTUAL_MULTIRUN_READINESS_SCHEMA_VERSION = "p7i.v1"


class MultirunReadinessStatus(StrEnum):
    VIRTUAL_EXECUTION_REVIEW_READY = "VIRTUAL_EXECUTION_REVIEW_READY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class MultirunReadinessPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_ready_runs: int = Field(default=3, ge=3)
    min_session_count: int = Field(default=3, ge=2)
    min_period_days: int = Field(default=2, ge=1)
    min_strategy_or_batch_count: int = Field(default=1, ge=1)
    max_single_run_loss_krw: Decimal = Field(default=Decimal("1000000"), ge=0)
    min_cumulative_pnl_proxy_krw: Decimal = Decimal("-1000000")


class PaperRunReadinessInput(BaseModel):
    """P7H promotion plus mandatory operator-safe metrics absent from P7H."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    promotion: PaperRunPromotionEvidence
    strategy_id: str = Field(min_length=1, max_length=120)
    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    session_date: date
    symbols: list[str] = Field(min_length=1)
    gross_notional_krw: Decimal = Field(ge=0)
    estimated_cost_krw: Decimal = Field(ge=0)
    estimated_tax_krw: Decimal = Field(ge=0)
    estimated_slippage_krw: Decimal = Field(ge=0)
    pnl_proxy_krw: Decimal
    rollback_count: int = Field(default=0, ge=0)
    input_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("strategy_id")
    @classmethod
    def normalize_strategy(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("strategy_id is required")
        return value

    @field_validator("symbols")
    @classmethod
    def normalize_symbols(cls, value: list[str]) -> list[str]:
        symbols = sorted({item.strip() for item in value if item.strip()})
        if not symbols or any(len(item) != 6 or not item.isdigit() for item in symbols):
            raise ValueError("symbols must contain six-digit KRX symbols")
        return symbols

    @model_validator(mode="after")
    def validate_input(self) -> "PaperRunReadinessInput":
        if self.estimated_cost_krw > self.gross_notional_krw:
            raise ValueError("estimated cost cannot exceed gross notional")
        if self.estimated_tax_krw > self.gross_notional_krw:
            raise ValueError("estimated tax cannot exceed gross notional")
        if self.estimated_slippage_krw > self.gross_notional_krw:
            raise ValueError("estimated slippage cannot exceed gross notional")
        if paper_run_readiness_input_fingerprint(self) != self.input_fingerprint:
            raise ValueError("paper run readiness input fingerprint mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


class MultirunReadinessMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    run_count: int = Field(gt=0)
    ready_promotion_count: int = Field(ge=0)
    ineligible_promotion_count: int = Field(ge=0)
    session_count: int = Field(gt=0)
    strategy_count: int = Field(gt=0)
    batch_count: int = Field(gt=0)
    period_days: int = Field(ge=1)
    total_executed_items: int = Field(ge=0)
    total_failed_items: int = Field(ge=0)
    total_skipped_items: int = Field(ge=0)
    total_cash_impact_krw: Decimal
    gross_notional_krw: Decimal = Field(ge=0)
    estimated_cost_krw: Decimal = Field(ge=0)
    estimated_tax_krw: Decimal = Field(ge=0)
    estimated_slippage_krw: Decimal = Field(ge=0)
    symbol_count: int = Field(gt=0)
    positive_cash_impact_count: int = Field(ge=0)
    negative_cash_impact_count: int = Field(ge=0)
    max_single_run_loss_krw: Decimal = Field(ge=0)
    cumulative_pnl_proxy_krw: Decimal
    replay_parity_rate: Decimal = Field(ge=0, le=1)
    failure_rate: Decimal = Field(ge=0, le=1)
    rollback_rate: Decimal = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_counts(self) -> "MultirunReadinessMetrics":
        if self.ready_promotion_count + self.ineligible_promotion_count != self.run_count:
            raise ValueError("promotion eligibility counts must equal run_count")
        if self.positive_cash_impact_count + self.negative_cash_impact_count > self.run_count:
            raise ValueError("cash impact counts cannot exceed run_count")
        return self


class KisVirtualMultirunReadinessEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_MULTIRUN_READINESS_SCHEMA_VERSION
    status: MultirunReadinessStatus
    policy: MultirunReadinessPolicy
    metrics: MultirunReadinessMetrics
    promotion_ids: list[str] = Field(min_length=1)
    paper_run_ids: list[str] = Field(min_length=1)
    paper_session_ids: list[str] = Field(min_length=1)
    input_fingerprints: list[str] = Field(min_length=1)
    reason_codes: list[str] = Field(min_length=1)
    virtual_execution_allowed: Literal[False] = False
    next_step: Literal["OPERATOR_VIRTUAL_EXECUTION_REVIEW"] = (
        "OPERATOR_VIRTUAL_EXECUTION_REVIEW"
    )
    network_calls: Literal[0] = 0
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator(
        "promotion_ids", "paper_run_ids", "paper_session_ids", "input_fingerprints"
    )
    @classmethod
    def require_sorted_unique(cls, value: list[str]) -> list[str]:
        normalized = sorted(set(value))
        if len(normalized) != len(value):
            raise ValueError("lineage IDs must be unique")
        return normalized

    @field_validator("reason_codes")
    @classmethod
    def normalize_reasons(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("reason_codes must not be empty")
        return normalized

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "KisVirtualMultirunReadinessEvidence":
        if not (
            len(self.promotion_ids)
            == len(self.paper_run_ids)
            == len(self.input_fingerprints)
            == self.metrics.run_count
        ):
            raise ValueError("run lineage counts must match metrics")
        expected = expected_multirun_status(self.policy, self.metrics)
        if self.status is not expected:
            raise ValueError("multi-run readiness status does not match evidence")
        fingerprint = kis_virtual_multirun_readiness_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("multi-run readiness fingerprint mismatch")
        if self.readiness_id != "MVR-" + fingerprint[:24]:
            raise ValueError("multi-run readiness ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


def expected_multirun_status(
    policy: MultirunReadinessPolicy,
    metrics: MultirunReadinessMetrics,
) -> MultirunReadinessStatus:
    if metrics.ineligible_promotion_count > 0:
        return MultirunReadinessStatus.FAIL
    sample_ready = (
        metrics.run_count >= policy.min_ready_runs
        and (
            metrics.session_count >= policy.min_session_count
            or metrics.period_days >= policy.min_period_days
        )
        and (
            metrics.strategy_count >= policy.min_strategy_or_batch_count
            or metrics.batch_count >= policy.min_strategy_or_batch_count
        )
    )
    risk_ready = (
        metrics.replay_parity_rate == Decimal("1")
        and metrics.failure_rate == 0
        and metrics.rollback_rate == 0
        and metrics.total_failed_items == 0
        and metrics.total_skipped_items == 0
        and metrics.max_single_run_loss_krw <= policy.max_single_run_loss_krw
        and metrics.cumulative_pnl_proxy_krw
        >= policy.min_cumulative_pnl_proxy_krw
    )
    if sample_ready and risk_ready:
        return MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
    return MultirunReadinessStatus.NOT_READY


def paper_run_readiness_input_fingerprint(
    value: PaperRunReadinessInput | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.pop("input_fingerprint", None)
    if "strategy_id" in payload:
        payload["strategy_id"] = str(payload["strategy_id"]).strip()
    if "symbols" in payload:
        payload["symbols"] = sorted(
            {str(symbol).strip() for symbol in payload["symbols"] if str(symbol).strip()}
        )
    return paper_fingerprint(payload)


def kis_virtual_multirun_readiness_fingerprint(
    value: KisVirtualMultirunReadinessEvidence | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_MULTIRUN_READINESS_SCHEMA_VERSION)
    for key in ("readiness_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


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
