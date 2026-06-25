"""P5I Candidate Order Preflight models with redacted evidence.

CRITICAL: Computed order quantity and price fields are REDACTED in all
external evidence and manifest outputs. Only boolean/redacted validation
fields may be stored externally.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION = "p5i.v1"


class CandidateOrderPreflightStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class CandidateOrderPreflightReasonCode(StrEnum):
    BUILDER_PASS = "BUILDER_PASS"
    BUILDER_BLOCKED = "BUILDER_BLOCKED"
    BUILDER_QUANTITY_ZERO = "BUILDER_QUANTITY_ZERO"
    BUILDER_INSUFFICIENT_CASH = "BUILDER_INSUFFICIENT_CASH"
    BUILDER_NO_POSITION = "BUILDER_NO_POSITION"
    BUILDER_HOLD_NO_ORDER = "BUILDER_HOLD_NO_ORDER"
    RISK_GUARD_PASS = "RISK_GUARD_PASS"
    RISK_GUARD_FAIL = "RISK_GUARD_FAIL"
    RISK_GUARD_WARN = "RISK_GUARD_WARN"
    RISK_POSITION_SIZE_EXCEEDED = "RISK_POSITION_SIZE_EXCEEDED"
    RISK_SECTOR_CONCENTRATION_EXCEEDED = "RISK_SECTOR_CONCENTRATION_EXCEEDED"
    RISK_LEVERAGE_FORBIDDEN = "RISK_LEVERAGE_FORBIDDEN"
    RISK_LIQUIDITY_EXCEEDED = "RISK_LIQUIDITY_EXCEEDED"
    RISK_CASH_RATIO_TOO_LOW = "RISK_CASH_RATIO_TOO_LOW"
    OMS_SUBMIT_FORBIDDEN = "OMS_SUBMIT_FORBIDDEN"
    APPROVAL_GATE_NOT_CALLED = "APPROVAL_GATE_NOT_CALLED"
    PREFLIGHT_PASS = "PREFLIGHT_PASS"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    EXECUTABLE_FIELD_FORBIDDEN = "EXECUTABLE_FIELD_FORBIDDEN"


FORBIDDEN_EXECUTABLE_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|^price$|order[_-]?(?:qty|quantity|price|value|id)|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"account[_-]?no|hashkey|tr[_-]?id|client[_-]?order[_-]?id)",
    re.IGNORECASE,
)

FORBIDDEN_RAW_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:candidate|broker|kis|risk|response|payload|data)|"
    r"(?:broker|kis|openrouter|glm|qwen)[_-]?raw|raw[_-]?response)",
    re.IGNORECASE,
)

SENSITIVE_KEY_RE = re.compile(
    r"(?:api[_-]?key|token|secret|password|account(?:[_-]?(?:no|number))?)",
    re.IGNORECASE,
)


class CandidateOrderPreflightEvidence(BaseModel):
    """Sanitized preflight evidence with REDACTED order fields.

    CRITICAL: This model never contains computed order quantity or price.
    Only boolean validation fields and redacted notional hints are stored.
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)
    side_hint: str = Field(min_length=1, max_length=10)

    current_weight: Decimal = Field(ge=0, le=1)
    target_weight: Decimal = Field(ge=0, le=1)
    weight_delta: Decimal = Field(ge=Decimal("-1"), le=1)

    builder_passed: bool = False
    builder_quantity_valid: bool = False
    builder_price_valid: bool = False
    builder_notional_within_limit: bool = False

    builder_notional_hint_krw: Decimal = Field(default=Decimal("0"), ge=0)
    builder_output_redacted: bool = True

    risk_guard_passed: bool = False
    risk_guard_allowed: bool = False
    risk_position_size_ok: bool = False
    risk_sector_concentration_ok: bool = False
    risk_leverage_ok: bool = False
    risk_liquidity_ok: bool = False
    risk_cash_ratio_ok: bool = False

    risk_guard_status: str | None = None
    risk_guard_score: Decimal = Field(default=Decimal("0"), ge=0)

    violation_codes: list[str] = Field(default_factory=list, max_length=30)
    warnings: list[str] = Field(default_factory=list, max_length=30)
    reason_codes: list[CandidateOrderPreflightReasonCode] = Field(min_length=1)

    next_stage_allowed: bool = False
    oms_submit_allowed: bool = False
    approval_gate_called: bool = False
    network_calls: int = Field(default=0, ge=0)

    @field_validator("violation_codes", "warnings")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[CandidateOrderPreflightReasonCode],
    ) -> list[CandidateOrderPreflightReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @model_validator(mode="after")
    def validate_safety_constraints(self) -> "CandidateOrderPreflightEvidence":
        if self.oms_submit_allowed:
            raise ValueError("OMS submit must remain forbidden at P5I preflight")
        if self.approval_gate_called:
            raise ValueError("Approval gate must not be called at P5I preflight")
        if self.network_calls != 0:
            raise ValueError("Network calls are forbidden at P5I preflight")
        return self

    def model_post_init(self, __context: Any) -> None:
        _assert_preflight_safe(self.model_dump(mode=""))


class CandidateOrderPreflightManifest(BaseModel):
    """Manifest for the candidate order preflight."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateOrderPreflightStatus
    evidence_count: int = Field(ge=0)
    reason_counts: dict[str, int]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)
    oms_submit_attempted: bool = False
    approval_gate_called: bool = False

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Preflight manifest created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_safety_constraints(self) -> "CandidateOrderPreflightManifest":
        if self.oms_submit_attempted:
            raise ValueError("OMS submit attempts are forbidden at P5I preflight")
        if self.approval_gate_called:
            raise ValueError("Approval gate must not be called at P5I preflight")
        if self.network_calls != 0:
            raise ValueError("Network calls are forbidden at P5I preflight")
        return self


class CandidateOrderPreflightSnapshot(BaseModel):
    """Full preflight snapshot with redacted evidence."""

    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateOrderPreflightStatus
    evidence: list[CandidateOrderPreflightEvidence]
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: CandidateOrderPreflightManifest

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Preflight snapshot created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_snapshot(self) -> "CandidateOrderPreflightSnapshot":
        if self.status is CandidateOrderPreflightStatus.PASS and self.errors:
            raise ValueError("PASS preflight snapshot cannot contain errors")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Preflight manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Preflight manifest output fingerprint mismatch")
        if self.manifest.evidence_count != len(self.evidence):
            raise ValueError("Preflight manifest evidence count mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        _assert_preflight_safe(self.model_dump(mode=""))


def _assert_preflight_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw payloads, and executable order fields."""
    _assert_no_forbidden_keys(value, path=path)
    _assert_no_sensitive_keys(value, path=path)


def _assert_no_forbidden_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if key_text.startswith("max_"):
                _assert_no_forbidden_keys(item, path=f"{path}.{key_text}")
                continue
            if FORBIDDEN_RAW_KEY_RE.search(key_text):
                raise ValueError(f"Raw preflight field is forbidden at {path}.{key_text}")
            if FORBIDDEN_EXECUTABLE_KEY_RE.search(key_text):
                raise ValueError(f"Executable field is forbidden at {path}.{key_text}")
            _assert_no_forbidden_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_forbidden_keys(item, path=f"{path}[{index}]")


def _assert_no_sensitive_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if SENSITIVE_KEY_RE.search(key_text):
                raise ValueError(f"Sensitive field is forbidden at {path}.{key_text}")
            _assert_no_sensitive_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_sensitive_keys(item, path=f"{path}[{index}]")
