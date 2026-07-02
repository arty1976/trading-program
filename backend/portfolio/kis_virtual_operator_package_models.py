"""P7K no-submit virtual-execution operator package models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunPersistenceStatus,
    MultirunReadinessReview,
    MultirunReadinessRevocation,
    MultirunReadinessSupersession,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    KisVirtualMultirunReadinessEvidence,
)


KIS_VIRTUAL_OPERATOR_PACKAGE_SCHEMA_VERSION = "p7k.v1"


class OperatorPackageStatus(StrEnum):
    OPERATOR_PACKAGE_READY = "OPERATOR_PACKAGE_READY"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    FAIL = "FAIL"


class RiskChecklistStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class VirtualOperatorPackagePolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_run_count: int = Field(default=3, ge=3)
    required_replay_parity_rate: Decimal = Field(default=Decimal("1"), ge=0, le=1)
    max_failure_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    max_rollback_rate: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    expected_policy_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_metrics_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    expected_readiness_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )


class OperatorPackageReadinessSource(BaseModel):
    """Typed, replay-verifiable subset of a P7J operator-safe export."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualMultirunReadinessEvidence
    readiness_status: MultirunPersistenceStatus
    reviews: list[MultirunReadinessReview] = Field(default_factory=list)
    revocations: list[MultirunReadinessRevocation] = Field(default_factory=list)
    superseded_by: MultirunReadinessSupersession | None = None
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    active_head: bool


class OperatorRiskChecklistItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(pattern=r"^P7K_[A-Z0-9_]+$")
    status: RiskChecklistStatus
    evidence: str = Field(min_length=1, max_length=300)


class NoSubmitAuthorizationEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authorization_reference: str = Field(pattern=r"^VOA-[0-9a-f]{24}$")
    authorization_type: Literal["ONE_TIME_OPERATOR_REVIEW_PACKAGE"] = (
        "ONE_TIME_OPERATOR_REVIEW_PACKAGE"
    )
    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    review_id: str | None = Field(default=None, pattern=r"^MVRV-[0-9a-f]{24}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    package_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: OperatorPackageStatus
    review_use_limit: Literal[1] = 1
    grants_execution_permission: Literal[False] = False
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
    def validate_reference(self) -> "NoSubmitAuthorizationEnvelope":
        expected = "VOA-" + no_submit_authorization_fingerprint(self)[:24]
        if self.authorization_reference != expected:
            raise ValueError("no-submit authorization reference mismatch")
        return self


class KisVirtualOperatorPackage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    package_id: str = Field(pattern=r"^VOP-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_OPERATOR_PACKAGE_SCHEMA_VERSION
    status: OperatorPackageStatus
    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    readiness_status: MultirunPersistenceStatus
    review_id: str | None = Field(default=None, pattern=r"^MVRV-[0-9a-f]{24}$")
    active_head: bool
    run_count: int = Field(gt=0)
    session_count: int = Field(gt=0)
    strategy_count: int = Field(gt=0)
    batch_count: int = Field(gt=0)
    replay_parity_rate: Decimal = Field(ge=0, le=1)
    failure_rate: Decimal = Field(ge=0, le=1)
    rollback_rate: Decimal = Field(ge=0, le=1)
    cumulative_pnl_proxy_krw: Decimal
    max_single_run_loss_krw: Decimal = Field(ge=0)
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    readiness_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    package_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_checklist: list[OperatorRiskChecklistItem] = Field(min_length=1)
    authorization_envelope: NoSubmitAuthorizationEnvelope
    reason_codes: list[str] = Field(min_length=1)
    next_step_recommendation: Literal["P8A_RISK_OMS_LIVE_GATE_DESIGN_ONLY"] = (
        "P8A_RISK_OMS_LIVE_GATE_DESIGN_ONLY"
    )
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
    def validate_package(self) -> "KisVirtualOperatorPackage":
        if self.authorization_envelope.readiness_id != self.readiness_id:
            raise ValueError("authorization readiness lineage mismatch")
        if self.authorization_envelope.review_id != self.review_id:
            raise ValueError("authorization review lineage mismatch")
        if self.authorization_envelope.readiness_fingerprint != self.readiness_fingerprint:
            raise ValueError("authorization readiness fingerprint mismatch")
        if self.authorization_envelope.policy_fingerprint != self.policy_fingerprint:
            raise ValueError("authorization policy fingerprint mismatch")
        if self.authorization_envelope.metrics_fingerprint != self.metrics_fingerprint:
            raise ValueError("authorization metrics fingerprint mismatch")
        if (
            self.authorization_envelope.package_policy_fingerprint
            != self.package_policy_fingerprint
        ):
            raise ValueError("authorization policy lineage mismatch")
        if self.authorization_envelope.source_status is not self.status:
            raise ValueError("authorization status mismatch")
        if self.status is OperatorPackageStatus.OPERATOR_PACKAGE_READY:
            if not self.active_head or self.review_id is None:
                raise ValueError("ready operator package requires active approved review")
            if (
                self.readiness_status
                is not MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW
            ):
                raise ValueError("ready package requires P7J review-ready status")
            if any(item.status is not RiskChecklistStatus.PASS for item in self.risk_checklist):
                raise ValueError("ready operator package requires a PASS checklist")
        fingerprint = kis_virtual_operator_package_fingerprint(self)
        if self.output_fingerprint != fingerprint:
            raise ValueError("operator package fingerprint mismatch")
        if self.package_id != "VOP-" + fingerprint[:24]:
            raise ValueError("operator package ID mismatch")
        return self


def operator_package_policy_fingerprint(
    policy: VirtualOperatorPackagePolicy,
) -> str:
    return paper_fingerprint(policy.model_dump(mode="json"))


def no_submit_authorization_fingerprint(
    value: NoSubmitAuthorizationEnvelope | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.pop("authorization_reference", None)
    return paper_fingerprint(payload)


def kis_virtual_operator_package_fingerprint(
    value: KisVirtualOperatorPackage | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_OPERATOR_PACKAGE_SCHEMA_VERSION)
    for key in ("package_id", "generated_at", "output_fingerprint"):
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
