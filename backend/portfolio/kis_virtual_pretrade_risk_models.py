"""P8E no-submit pre-trade risk evaluation models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_risk_policy_models import (
    VersionedRiskPolicyContract,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
)


KIS_VIRTUAL_PRETRADE_RISK_SCHEMA_VERSION = "p8e.v1"


class PretradeRiskStatus(StrEnum):
    RISK_PASS = "RISK_PASS"
    RISK_REJECT = "RISK_REJECT"
    FAIL = "FAIL"


class CandidateOrderSide(StrEnum):
    BUY = "BUY"
    SELL = "SELL"


class CandidateOrderDraft(BaseModel):
    """An internal order intent draft (never a broker order, never submitted)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    internal_order_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: CandidateOrderSide
    quantity: int = Field(gt=0)
    limit_price_krw: Decimal = Field(gt=0)
    notional_krw: Decimal = Field(gt=0)
    sector: str | None = Field(default=None, max_length=120)
    strategy_id: str | None = Field(default=None, max_length=120)
    draft_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    submitted: Literal[False] = False

    @model_validator(mode="after")
    def validate_draft(self) -> "CandidateOrderDraft":
        if self.notional_krw != self.limit_price_krw * self.quantity:
            raise ValueError("notional_krw must equal limit_price_krw * quantity")
        if candidate_order_draft_fingerprint(self) != self.draft_fingerprint:
            raise ValueError("candidate order draft fingerprint mismatch")
        return self


class RiskEvaluationContext(BaseModel):
    """Point-in-time market and portfolio context for a pre-trade evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    now: datetime
    market_session: str = Field(min_length=1, max_length=60)
    quote_timestamp: datetime | None = None
    quote_price_krw: Decimal | None = Field(default=None, gt=0)
    upper_price_limit_krw: Decimal | None = Field(default=None, gt=0)
    lower_price_limit_krw: Decimal | None = Field(default=None, gt=0)
    trading_halt_flag: bool = False
    kill_switch_active: bool = False
    available_cash_krw: Decimal = Field(ge=0)
    holdings_by_symbol: dict[str, int] = Field(default_factory=dict)
    current_symbol_exposure_pct: Decimal = Field(ge=0)
    current_sector_exposure_pct: Decimal = Field(ge=0)
    open_order_count: int = Field(ge=0)
    pending_order_symbols: list[str] = Field(default_factory=list)
    duplicate_order_refs: list[str] = Field(default_factory=list)
    daily_notional_used_krw: Decimal = Field(ge=0)
    realized_loss_today_krw: Decimal = Field(ge=0)

    @field_validator("market_session")
    @classmethod
    def normalize_session(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("market_session is required")
        return normalized

    @field_validator("pending_order_symbols", "duplicate_order_refs")
    @classmethod
    def normalize_list(cls, value: list[str]) -> list[str]:
        return sorted({item.strip() for item in value if item.strip()})

    @field_validator("now", "quote_timestamp")
    @classmethod
    def require_aware(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("context timestamps must be timezone-aware")
        return value


class ActiveRiskPolicySource(BaseModel):
    """A P8D ACTIVE_READY_CANDIDATE policy condensed for pre-trade evaluation."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    policy_version: str = Field(min_length=1, max_length=120)
    lifecycle_status: RiskPolicyPersistenceStatus
    effective_from: datetime
    effective_until: datetime | None = None
    policy: VersionedRiskPolicyContract
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("effective_from", "effective_until")
    @classmethod
    def require_aware(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("policy effective window must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_source(self) -> "ActiveRiskPolicySource":
        if active_risk_policy_source_fingerprint(self) != self.source_fingerprint:
            raise ValueError("active risk-policy source fingerprint mismatch")
        return self


class PretradeCheckResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_name: str = Field(min_length=1, max_length=120)
    evaluated: bool
    passed: bool
    missing_context: bool = False
    reason_code: str = Field(min_length=1, max_length=120)
    detail: str = Field(default="", max_length=300)


class NoSubmitPretradeStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evaluation_only: Literal[True] = True
    grants_order_permission: Literal[False] = False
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


class KisVirtualPretradeRiskEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    pretrade_risk_id: str = Field(pattern=r"^PRE-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_PRETRADE_RISK_SCHEMA_VERSION
    status: PretradeRiskStatus
    policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    policy_version: str = Field(min_length=1, max_length=120)
    policy_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidates: list[CandidateOrderDraft] = Field(min_length=1)
    draft_fingerprints: list[str]
    batch_notional_krw: Decimal = Field(ge=0)
    context_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    check_results: list[PretradeCheckResult] = Field(min_length=1)
    reason_codes: list[str] = Field(min_length=1)
    missing_context: list[str] = Field(default_factory=list)
    no_submit_status: NoSubmitPretradeStatus
    next_step_recommendation: str = "P8F_PRETRADE_RISK_PERSISTENCE_REVIEW_ONLY"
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
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes", "missing_context")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_evidence(self) -> "KisVirtualPretradeRiskEvidence":
        expected_drafts = [item.draft_fingerprint for item in self.candidates]
        if self.draft_fingerprints != expected_drafts:
            raise ValueError("draft fingerprints must match candidate order drafts")
        if self.status is PretradeRiskStatus.FAIL and not self.missing_context:
            raise ValueError("FAIL requires at least one missing-context reason")
        if self.status is PretradeRiskStatus.RISK_PASS and any(
            not item.passed for item in self.check_results if item.evaluated
        ):
            raise ValueError("RISK_PASS requires all evaluated checks to pass")
        fingerprint = kis_virtual_pretrade_risk_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("pre-trade risk evidence fingerprint mismatch")
        if self.pretrade_risk_id != "PRE-" + fingerprint[:24]:
            raise ValueError("pre-trade risk evidence ID mismatch")
        return self


_CANDIDATE_DRAFT_FINGERPRINT_FIELDS = (
    "internal_order_id",
    "client_intent_ref",
    "symbol",
    "side",
    "quantity",
    "limit_price_krw",
    "notional_krw",
    "sector",
    "strategy_id",
)


def candidate_order_draft_fingerprint(
    draft: CandidateOrderDraft | dict[str, Any],
) -> str:
    get = (lambda field: getattr(draft, field)) if isinstance(
        draft, BaseModel
    ) else draft.get
    side = get("side")
    payload = {
        "internal_order_id": get("internal_order_id"),
        "client_intent_ref": get("client_intent_ref"),
        "symbol": get("symbol"),
        "side": side.value if isinstance(side, StrEnum) else side,
        "quantity": None if get("quantity") is None else int(get("quantity")),
        "limit_price_krw": _decimal_text(get("limit_price_krw")),
        "notional_krw": _decimal_text(get("notional_krw")),
        "sector": get("sector"),
        "strategy_id": get("strategy_id"),
    }
    return paper_fingerprint(_jsonable(payload))


def _decimal_text(value: Any) -> str | None:
    if value is None:
        return None
    return format(Decimal(str(value)).normalize(), "f")


def risk_evaluation_context_fingerprint(
    context: RiskEvaluationContext | dict[str, Any],
) -> str:
    payload = (
        context.model_dump(mode="python")
        if isinstance(context, BaseModel)
        else dict(context)
    )
    return paper_fingerprint(_jsonable(payload))


def active_risk_policy_source_fingerprint(
    source: ActiveRiskPolicySource | dict[str, Any],
) -> str:
    if isinstance(source, ActiveRiskPolicySource):
        payload = {
            "policy_id": source.policy_id,
            "policy_version": source.policy_version,
            "lifecycle_status": source.lifecycle_status.value,
            "effective_from": source.effective_from,
            "effective_until": source.effective_until,
            "policy": source.policy.model_dump(mode="python"),
            "output_fingerprint": source.output_fingerprint,
        }
    else:
        payload = dict(source)
        payload.pop("source_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def kis_virtual_pretrade_risk_fingerprint(
    value: KisVirtualPretradeRiskEvidence | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="python")
        if isinstance(value, BaseModel)
        else dict(value)
    )
    payload.setdefault("schema_version", KIS_VIRTUAL_PRETRADE_RISK_SCHEMA_VERSION)
    for key in ("pretrade_risk_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(_jsonable(payload))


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
