"""P5F AI decision bridge and target-alignment schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.ai.candidate_evidence_models import assert_safe_evidence
from backend.ai.validation_result import AIDecisionValidationResult
from backend.data.factor_models import MarketRegime
from backend.strategy.target_weight_models import (
    AllocationReasonCode,
    TargetWeightLineage,
)


AI_DECISION_BRIDGE_SCHEMA_VERSION = "p5f.v1"
AI_DECISION_SCHEMA_ID = "docs/schemas/ai_decision.schema.json"


class AIDecisionBridgeStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class AIDecisionBridgeReasonCode(StrEnum):
    TARGET_SNAPSHOT_NOT_PASS = "TARGET_SNAPSHOT_NOT_PASS"
    MARKET_REGIME_CRISIS = "MARKET_REGIME_CRISIS"
    LINEAGE_MISMATCH = "LINEAGE_MISMATCH"
    UPSTREAM_NETWORK_CALLS_NOT_ZERO = "UPSTREAM_NETWORK_CALLS_NOT_ZERO"
    SYMBOL_NOT_ALLOWED = "SYMBOL_NOT_ALLOWED"
    STRATEGY_MISMATCH = "STRATEGY_MISMATCH"
    TARGET_WEIGHT_EXCEEDS_BOUND = "TARGET_WEIGHT_EXCEEDS_BOUND"
    REASON_CODE_NOT_ALLOWED = "REASON_CODE_NOT_ALLOWED"
    EXECUTABLE_FIELD_FORBIDDEN = "EXECUTABLE_FIELD_FORBIDDEN"
    SECRET_FIELD_FORBIDDEN = "SECRET_FIELD_FORBIDDEN"
    RAW_RESPONSE_FORBIDDEN = "RAW_RESPONSE_FORBIDDEN"
    AI_VALIDATOR_REJECTED = "AI_VALIDATOR_REJECTED"
    DECISION_BRIDGE_PASS = "DECISION_BRIDGE_PASS"


class AIDecisionInputItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    rank: int = Field(ge=1)
    suggested_target_weight: Decimal = Field(ge=0, le=1)
    maximum_target_weight: Decimal = Field(ge=0, le=1)
    allowed_reason_codes: list[str] = Field(min_length=1, max_length=10)
    allocation_reason_codes: list[AllocationReasonCode] = Field(min_length=1)
    source_factor_reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    evidence_summary: dict[str, Any] = Field(default_factory=dict)
    lineage: TargetWeightLineage

    @field_validator("allowed_reason_codes", "source_factor_reason_codes", "risk_notes")
    @classmethod
    def normalize_code_list(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    def model_post_init(self, __context: Any) -> None:
        assert_decision_bridge_safe(self.model_dump(mode="json"))


class AIDecisionInputPacket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str = Field(min_length=1, max_length=160)
    schema_version: str = AI_DECISION_BRIDGE_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    market_regime: MarketRegime
    allowed_symbols: list[str] = Field(min_length=1)
    decision_items: list[AIDecisionInputItem] = Field(min_length=1)
    lineage: TargetWeightLineage
    output_contract: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("AI decision input packet created_at must be timezone-aware")
        return value

    @field_validator("allowed_symbols")
    @classmethod
    def unique_symbols(cls, value: list[str]) -> list[str]:
        return sorted({item.strip() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_packet(self) -> "AIDecisionInputPacket":
        item_symbols = sorted({item.symbol for item in self.decision_items})
        if item_symbols != self.allowed_symbols:
            raise ValueError("Input packet allowed_symbols must match decision_items")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_decision_bridge_safe(self.model_dump(mode="json"))


class TargetWeightBoundedDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str | None = Field(default=None, max_length=60)
    strategy_id: str = Field(min_length=1, max_length=100)
    decision: Literal["BUY", "SELL", "HOLD", "REDUCE", "EXIT"]
    confidence: Decimal = Field(ge=0, le=1)
    target_weight: Decimal = Field(ge=0, le=1)
    max_order_value: int | None = Field(default=None, ge=0)
    reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    invalidate_if: list[str] = Field(default_factory=list, max_length=10)
    reason_text: str | None = Field(default=None, max_length=1000)
    valid_until: datetime
    lineage: TargetWeightLineage
    bridge_status: AIDecisionBridgeStatus = AIDecisionBridgeStatus.PASS
    bridge_reason_codes: list[AIDecisionBridgeReasonCode] = Field(
        default_factory=lambda: [AIDecisionBridgeReasonCode.DECISION_BRIDGE_PASS]
    )

    @field_validator("reason_codes", "risk_notes", "invalidate_if")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @field_validator("valid_until")
    @classmethod
    def validate_valid_until(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("valid_until must be timezone-aware")
        return value

    @field_validator("bridge_reason_codes")
    @classmethod
    def unique_bridge_reasons(
        cls,
        value: list[AIDecisionBridgeReasonCode],
    ) -> list[AIDecisionBridgeReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    def model_post_init(self, __context: Any) -> None:
        assert_decision_bridge_safe(self.model_dump(mode="json"))


class AIDecisionBridgeResult(BaseModel):
    model_config = ConfigDict(extra="forbid", arbitrary_types_allowed=True)

    status: AIDecisionBridgeStatus
    decision: TargetWeightBoundedDecision | None = None
    reason_codes: list[AIDecisionBridgeReasonCode] = Field(min_length=1)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    network_calls: int = Field(default=0, ge=0)
    validator_result: AIDecisionValidationResult | None = None
    safe_event: dict[str, Any]

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[AIDecisionBridgeReasonCode],
    ) -> list[AIDecisionBridgeReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @model_validator(mode="after")
    def validate_result(self) -> "AIDecisionBridgeResult":
        if self.status is AIDecisionBridgeStatus.PASS:
            if self.errors:
                raise ValueError("PASS bridge result cannot contain errors")
            if self.decision is None:
                raise ValueError("PASS bridge result requires a decision")
        if self.status is AIDecisionBridgeStatus.FAIL and not self.errors:
            raise ValueError("FAIL bridge result requires errors")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_decision_bridge_safe(self.model_dump(mode="json"))


FORBIDDEN_EXECUTABLE_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|order[_-]?qty|order[_-]?quantity|order[_-]?price|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"account[_-]?no|hashkey|tr[_-]?id)",
    re.IGNORECASE,
)
FORBIDDEN_RAW_RESPONSE_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:qwen|glm|openrouter|ai|response|payload|data)|"
    r"(?:qwen|glm|openrouter|ai)[_-]?raw|raw[_-]?response)",
    re.IGNORECASE,
)


def assert_decision_bridge_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw AI payloads, and executable trade fields."""
    _assert_no_bridge_forbidden_keys(value, path=path)
    try:
        assert_safe_evidence(value)
    except ValueError as exc:
        message = str(exc)
        if "Raw data field" in message:
            raise ValueError(f"Raw response field is forbidden: {message}") from exc
        raise


def _assert_no_bridge_forbidden_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if FORBIDDEN_RAW_RESPONSE_KEY_RE.search(key_text):
                raise ValueError(f"Raw response field is forbidden at {path}.{key_text}")
            if FORBIDDEN_EXECUTABLE_KEY_RE.search(key_text):
                raise ValueError(f"Executable field is forbidden at {path}.{key_text}")
            _assert_no_bridge_forbidden_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_bridge_forbidden_keys(item, path=f"{path}[{index}]")
