"""P8B durable live-gate design review and lifecycle models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
)


KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION = "p8b.v1"


class LiveGateDesignReviewDecision(StrEnum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class LiveGateDesignPersistenceStatus(StrEnum):
    READY_FOR_IMPLEMENTATION = "READY_FOR_IMPLEMENTATION"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"
    REVOKED = "REVOKED"
    SUPERSEDED = "SUPERSEDED"


class LiveGateDesignReview(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    review_id: str = Field(pattern=r"^VGDR-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION
    design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
    operator_name: str = Field(min_length=1, max_length=120)
    decision: LiveGateDesignReviewDecision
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
    def validate_identifier(self) -> "LiveGateDesignReview":
        expected = "VGDR-" + live_gate_design_review_fingerprint(self)[:24]
        if self.review_id != expected:
            raise ValueError("live-gate design review ID mismatch")
        return self


class LiveGateDesignRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    revocation_id: str = Field(pattern=r"^VGDK-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION
    design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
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
    def validate_identifier(self) -> "LiveGateDesignRevocation":
        expected = "VGDK-" + live_gate_design_revocation_fingerprint(self)[:24]
        if self.revocation_id != expected:
            raise ValueError("live-gate design revocation ID mismatch")
        return self


class LiveGateDesignSupersession(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    supersession_id: str = Field(pattern=r"^VGDS-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION
    old_design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
    new_design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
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
    def validate_identifier(self) -> "LiveGateDesignSupersession":
        if self.old_design_id == self.new_design_id:
            raise ValueError("live-gate design cannot supersede itself")
        expected = "VGDS-" + live_gate_design_supersession_fingerprint(self)[:24]
        if self.supersession_id != expected:
            raise ValueError("live-gate design supersession ID mismatch")
        return self


class StoredLiveGateDesign(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    evidence: KisVirtualLiveGateDesignEvidence
    reviews: list[LiveGateDesignReview] = Field(default_factory=list)
    revocations: list[LiveGateDesignRevocation] = Field(default_factory=list)
    superseded_by: LiveGateDesignSupersession | None = None
    supersedes: list[LiveGateDesignSupersession] = Field(default_factory=list)
    design_status: LiveGateDesignPersistenceStatus
    contract_fingerprints: dict[str, str]
    persisted_at: datetime

    @field_validator("contract_fingerprints")
    @classmethod
    def validate_contract_fingerprints(cls, value: dict[str, str]) -> dict[str, str]:
        if set(value) != set(LIVE_GATE_DESIGN_CONTRACT_FIELDS):
            raise ValueError("all eight live-gate contract fingerprints are required")
        if any(len(item) != 64 for item in value.values()):
            raise ValueError("invalid live-gate contract fingerprint")
        return dict(sorted(value.items()))


class LiveGateDesignPersistenceReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_status: str
    stored: bool
    idempotent: bool


LIVE_GATE_DESIGN_CONTRACT_FIELDS = (
    "risk_policy_contract",
    "oms_boundary_contract",
    "live_gate_contract",
    "reconciliation_contract",
    "operator_approval_contract",
    "kill_switch_contract",
    "audit_log_contract",
    "rollback_contract",
)


def live_gate_design_contract_fingerprints(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> dict[str, str]:
    return {
        field: paper_fingerprint(getattr(evidence, field).model_dump(mode="json"))
        for field in LIVE_GATE_DESIGN_CONTRACT_FIELDS
    }


def live_gate_design_storage_payload(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> dict[str, Any]:
    """Return a replayable payload without a broker identifier field name."""
    payload = evidence.model_dump(mode="json")
    oms = dict(payload["oms_boundary_contract"])
    oms["external_order_identifier_pre_submission_forbidden"] = oms.pop(
        "broker_order_id_pre_submission_forbidden"
    )
    payload["oms_boundary_contract"] = oms
    return payload


def live_gate_design_from_storage_payload(
    payload: dict[str, Any],
) -> KisVirtualLiveGateDesignEvidence:
    restored = _jsonable(dict(payload))
    oms = dict(restored.get("oms_boundary_contract") or {})
    try:
        oms["broker_order_id_pre_submission_forbidden"] = oms.pop(
            "external_order_identifier_pre_submission_forbidden"
        )
    except KeyError as exc:
        raise ValueError("safe live-gate design replay field is missing") from exc
    restored["oms_boundary_contract"] = oms
    return KisVirtualLiveGateDesignEvidence.model_validate(restored)


def live_gate_design_review_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "review_id")


def live_gate_design_revocation_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "revocation_id")


def live_gate_design_supersession_fingerprint(value: BaseModel | dict[str, Any]) -> str:
    return _event_fingerprint(value, "supersession_id")


def _event_fingerprint(value: BaseModel | dict[str, Any], identifier: str) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, BaseModel)
        else _jsonable(dict(value))
    )
    payload.setdefault(
        "schema_version", KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION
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
