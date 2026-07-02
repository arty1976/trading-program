"""P8D durable versioned risk-policy review and lifecycle models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_risk_policy_models import (
    RISK_POLICY_REQUIRED_CHECK_FIELDS,
    KisVirtualRiskPolicyEvidence,
    VersionedRiskPolicyContract,
)


KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION = "p8d.v1"

# Numeric thresholds persisted as canonical decimal/integer columns for replay.
RISK_POLICY_DECIMAL_THRESHOLDS = (
    "max_order_notional_krw",
    "max_batch_notional_krw",
    "max_daily_notional_krw",
    "max_symbol_exposure_pct",
    "max_sector_exposure_pct",
    "max_loss_limit_krw",
    "min_cash_buffer_krw",
    "max_price_deviation_bps",
)
RISK_POLICY_INTEGER_THRESHOLDS = (
    "max_open_orders",
    "max_stale_quote_seconds",
)


class RiskPolicyReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class RiskPolicyPersistenceStatus(StrEnum):
    ACTIVE_READY_CANDIDATE = "ACTIVE_READY_CANDIDATE"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"
    REVOKED = "REVOKED"
    SUPERSEDED = "SUPERSEDED"


class RiskPolicyReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^VRPR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION
    policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: RiskPolicyReviewDecision
    reason: str = Field(min_length=1, max_length=500)
    reviewed_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("reviewed_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "RiskPolicyReview":
        expected = "VRPR-" + risk_policy_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("risk-policy review ID mismatch")
        return self


class RiskPolicyRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revocation_id: str = Field(pattern=r"^VRPK-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION
    policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    revoked_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("revoked_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("revoked_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "RiskPolicyRevocation":
        expected = "VRPK-" + risk_policy_revocation_fingerprint(self)[:24]
        if self.revocation_id != expected:
            raise ValueError("risk-policy revocation ID mismatch")
        return self


class RiskPolicySupersession(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    supersession_id: str = Field(pattern=r"^VRPS-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION
    old_policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    new_policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=1, max_length=500)
    superseded_at: datetime

    @field_validator("operator_name", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("operator_name and reason are required")
        return value

    @field_validator("superseded_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("superseded_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_identifier(self) -> "RiskPolicySupersession":
        if self.old_policy_id == self.new_policy_id:
            raise ValueError("risk policy cannot supersede itself")
        expected = "VRPS-" + risk_policy_supersession_fingerprint(self)[:24]
        if self.supersession_id != expected:
            raise ValueError("risk-policy supersession ID mismatch")
        return self


class RiskPolicyCheckRow(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    check_name: str = Field(min_length=1, max_length=120)
    required: bool
    enabled: bool
    check_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_fingerprint(self) -> "RiskPolicyCheckRow":
        if risk_policy_check_fingerprint(
            self.check_name, self.required, self.enabled
        ) != self.check_fingerprint:
            raise ValueError("risk-policy check fingerprint mismatch")
        return self


class StoredRiskPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualRiskPolicyEvidence
    checks: list[RiskPolicyCheckRow]
    reviews: list[RiskPolicyReview] = Field(default_factory=list)
    revocations: list[RiskPolicyRevocation] = Field(default_factory=list)
    superseded_by: RiskPolicySupersession | None = None
    supersedes: list[RiskPolicySupersession] = Field(default_factory=list)
    policy_status: RiskPolicyPersistenceStatus
    persisted_at: datetime

    @field_validator("checks")
    @classmethod
    def validate_checks(cls, value: list[RiskPolicyCheckRow]) -> list[RiskPolicyCheckRow]:
        names = [item.check_name for item in value]
        if sorted(names) != sorted(RISK_POLICY_REQUIRED_CHECK_FIELDS):
            raise ValueError("all versioned risk-policy checks are required")
        return sorted(value, key=lambda item: item.check_name)


class RiskPolicyPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    policy_id: str = Field(pattern=r"^VRP-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


class ActiveRiskPolicyResolution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    resolved: bool
    as_of: datetime
    reason: str
    policy_id: str | None = None
    policy_version: str | None = None
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    order_submission_allowed: bool = False


def risk_policy_check_fingerprint(
    check_name: str, required: bool, enabled: bool
) -> str:
    return paper_fingerprint(
        {"check_name": check_name, "required": required, "enabled": enabled}
    )


def risk_policy_check_rows(
    policy: VersionedRiskPolicyContract,
) -> list[RiskPolicyCheckRow]:
    rows: list[RiskPolicyCheckRow] = []
    for field in RISK_POLICY_REQUIRED_CHECK_FIELDS:
        enabled = getattr(policy, field) is True
        rows.append(
            RiskPolicyCheckRow(
                check_name=field,
                required=True,
                enabled=enabled,
                check_fingerprint=risk_policy_check_fingerprint(field, True, enabled),
            )
        )
    return sorted(rows, key=lambda item: item.check_name)


def risk_policy_threshold_columns(
    policy: VersionedRiskPolicyContract,
) -> dict[str, Any]:
    columns: dict[str, Any] = {}
    for field in RISK_POLICY_DECIMAL_THRESHOLDS:
        value = getattr(policy, field)
        columns[field] = None if value is None else format(Decimal(value).normalize(), "f")
    for field in RISK_POLICY_INTEGER_THRESHOLDS:
        value = getattr(policy, field)
        columns[field] = None if value is None else int(value)
    return columns


def risk_policy_storage_payload(
    evidence: KisVirtualRiskPolicyEvidence,
) -> dict[str, Any]:
    """Return a replayable, secret-free JSON payload for the risk-policy evidence."""
    return evidence.model_dump(mode="json")


def risk_policy_from_storage_payload(
    payload: dict[str, Any],
) -> KisVirtualRiskPolicyEvidence:
    return KisVirtualRiskPolicyEvidence.model_validate(_jsonable(dict(payload)))


def risk_policy_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "review_id")


def risk_policy_revocation_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "revocation_id")


def risk_policy_supersession_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "supersession_id")


def _event_fingerprint(value: BaseModel | dict[str, Any], identifier: str) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION
    )
    payload.pop(identifier, None)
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
