"""P8C versioned pre-trade risk policy evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
    LiveGateDesignReview,
    LiveGateDesignRevocation,
    LiveGateDesignSupersession,
)


KIS_VIRTUAL_RISK_POLICY_SCHEMA_VERSION = "p8c.v1"

RISK_POLICY_REQUIRED_FIELDS = (
    "policy_version",
    "effective_from",
    "max_order_notional_krw",
    "max_batch_notional_krw",
    "max_daily_notional_krw",
    "max_symbol_exposure_pct",
    "max_sector_exposure_pct",
    "max_loss_limit_krw",
    "max_open_orders",
    "min_cash_buffer_krw",
    "max_price_deviation_bps",
    "max_stale_quote_seconds",
    "allowed_market_sessions",
    "price_band_check_required",
    "trading_halt_check_required",
    "duplicate_order_check_required",
    "pending_order_conflict_check_required",
    "holdings_available_check_required",
    "cash_available_check_required",
    "kill_switch_required",
)

RISK_POLICY_NUMERIC_FIELDS = (
    "max_order_notional_krw",
    "max_batch_notional_krw",
    "max_daily_notional_krw",
    "max_symbol_exposure_pct",
    "max_sector_exposure_pct",
    "max_loss_limit_krw",
    "max_open_orders",
    "min_cash_buffer_krw",
    "max_price_deviation_bps",
    "max_stale_quote_seconds",
)

RISK_POLICY_REQUIRED_CHECK_FIELDS = (
    "price_band_check_required",
    "trading_halt_check_required",
    "duplicate_order_check_required",
    "pending_order_conflict_check_required",
    "holdings_available_check_required",
    "cash_available_check_required",
    "kill_switch_required",
)


class RiskPolicyStatus(StrEnum):
    RISK_POLICY_READY = "RISK_POLICY_READY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class VersionedRiskPolicyContract(BaseModel):
    """Typed policy draft retained even when completeness validation fails."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_version: str | None = Field(default=None, max_length=120)
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    max_order_notional_krw: Decimal | None = None
    max_batch_notional_krw: Decimal | None = None
    max_daily_notional_krw: Decimal | None = None
    max_symbol_exposure_pct: Decimal | None = None
    max_sector_exposure_pct: Decimal | None = None
    max_loss_limit_krw: Decimal | None = None
    max_open_orders: int | None = None
    min_cash_buffer_krw: Decimal | None = None
    max_price_deviation_bps: Decimal | None = None
    max_stale_quote_seconds: int | None = None
    allowed_market_sessions: list[str] = Field(default_factory=list)
    price_band_check_required: bool | None = None
    trading_halt_check_required: bool | None = None
    duplicate_order_check_required: bool | None = None
    pending_order_conflict_check_required: bool | None = None
    holdings_available_check_required: bool | None = None
    cash_available_check_required: bool | None = None
    kill_switch_required: bool | None = None

    @field_validator("policy_version")
    @classmethod
    def normalize_version(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("allowed_market_sessions")
    @classmethod
    def normalize_market_sessions(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


# Input-oriented alias retained for callers that distinguish draft from contract.
KisVirtualRiskPolicyDraft = VersionedRiskPolicyContract


class RiskPolicyDesignSource(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualLiveGateDesignEvidence
    design_status: LiveGateDesignPersistenceStatus
    reviews: list[LiveGateDesignReview] = Field(default_factory=list)
    revocations: list[LiveGateDesignRevocation] = Field(default_factory=list)
    superseded_by: LiveGateDesignSupersession | None = None
    contract_fingerprints: dict[str, str]
    active_head: bool
    source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_source_fingerprint(self) -> "RiskPolicyDesignSource":
        if risk_policy_design_source_fingerprint(self) != self.source_fingerprint:
            raise ValueError("risk-policy design source fingerprint mismatch")
        return self


class NoSubmitRiskPolicyStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_only: Literal[True] = True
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


class KisVirtualRiskPolicyEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    risk_policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_RISK_POLICY_SCHEMA_VERSION
    status: RiskPolicyStatus
    design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
    design_status: LiveGateDesignPersistenceStatus
    design_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    design_source_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: VersionedRiskPolicyContract
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    missing_fields: list[str] = Field(default_factory=list)
    invalid_fields: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(min_length=1)
    no_submit_status: NoSubmitRiskPolicyStatus
    next_step_recommendation: str = "P8D_RISK_POLICY_PERSISTENCE_REVIEW_ONLY"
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

    @field_validator("missing_fields", "invalid_fields", "reason_codes")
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
    def validate_evidence(self) -> "KisVirtualRiskPolicyEvidence":
        if not self.reason_codes:
            raise ValueError("risk-policy reason codes are required")
        if versioned_risk_policy_fingerprint(self.policy) != self.policy_fingerprint:
            raise ValueError("versioned risk-policy fingerprint mismatch")
        if self.status is RiskPolicyStatus.RISK_POLICY_READY:
            if self.design_status is not LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION:
                raise ValueError("RISK_POLICY_READY requires READY_FOR_IMPLEMENTATION")
            if self.missing_fields or self.invalid_fields:
                raise ValueError("RISK_POLICY_READY requires a complete valid policy")
        if self.status is RiskPolicyStatus.NOT_READY and self.invalid_fields:
            raise ValueError("invalid policy fields require FAIL")
        fingerprint = kis_virtual_risk_policy_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("risk-policy evidence fingerprint mismatch")
        if self.risk_policy_id != "VRP-" + fingerprint[:24]:
            raise ValueError("risk-policy evidence ID mismatch")
        return self


def versioned_risk_policy_fingerprint(
    policy: VersionedRiskPolicyContract | dict[str, Any],
) -> str:
    payload = (
        policy.model_dump(mode="python")
        if isinstance(policy, BaseModel)
        else dict(policy)
    )
    return paper_fingerprint(_jsonable(payload))


def risk_policy_design_source_fingerprint(
    value: RiskPolicyDesignSource | dict[str, Any],
) -> str:
    if isinstance(value, RiskPolicyDesignSource):
        payload = {
            "design_id": value.evidence.design_id,
            "design_output_fingerprint": value.evidence.output_fingerprint,
            "design_status": value.design_status.value,
            "review_ids": sorted(item.review_id for item in value.reviews),
            "revocation_ids": sorted(item.revocation_id for item in value.revocations),
            "supersession_id": (
                value.superseded_by.supersession_id if value.superseded_by else None
            ),
            "contract_fingerprints": value.contract_fingerprints,
            "active_head": value.active_head,
        }
    else:
        payload = dict(value)
        payload.pop("source_fingerprint", None)
    return paper_fingerprint(_jsonable(payload))


def kis_virtual_risk_policy_fingerprint(
    value: KisVirtualRiskPolicyEvidence | dict[str, Any],
) -> str:
    payload = (
        value.model_dump(mode="python")
        if isinstance(value, BaseModel)
        else dict(value)
    )
    payload.setdefault("schema_version", KIS_VIRTUAL_RISK_POLICY_SCHEMA_VERSION)
    for key in ("risk_policy_id", "generated_at", "output_fingerprint"):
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
