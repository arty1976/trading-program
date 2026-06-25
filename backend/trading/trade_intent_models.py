"""P5H trade-intent delta schemas.

These models describe pre-order intent deltas only. They never contain
executable broker instructions.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.ai.candidate_evidence_models import assert_safe_evidence
from backend.ai.decision_bridge_models import AIDecisionBridgeStatus


TRADE_INTENT_SCHEMA_VERSION = "p5h.v1"


class TradeIntentStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class TradeIntentSideHint(StrEnum):
    BUY = "BUY"
    SELL = "SELL"
    REDUCE = "REDUCE"
    EXIT = "EXIT"
    HOLD = "HOLD"


class TradeIntentReasonCode(StrEnum):
    TARGET_SNAPSHOT_NOT_PASS = "TARGET_SNAPSHOT_NOT_PASS"
    AI_BRIDGE_NOT_PASS = "AI_BRIDGE_NOT_PASS"
    PORTFOLIO_STATE_NOT_PASS = "PORTFOLIO_STATE_NOT_PASS"
    LINEAGE_MISMATCH = "LINEAGE_MISMATCH"
    UPSTREAM_NETWORK_CALLS_NOT_ZERO = "UPSTREAM_NETWORK_CALLS_NOT_ZERO"
    PENDING_CONFLICT = "PENDING_CONFLICT"
    CASH_INSUFFICIENT = "CASH_INSUFFICIENT"
    EXPOSURE_LIMIT_EXCEEDED = "EXPOSURE_LIMIT_EXCEEDED"
    DAILY_USAGE_EXCEEDED = "DAILY_USAGE_EXCEEDED"
    DECISION_SIDE_MISMATCH = "DECISION_SIDE_MISMATCH"
    TARGET_SYMBOL_MISSING = "TARGET_SYMBOL_MISSING"
    TARGET_DELTA_BUY = "TARGET_DELTA_BUY"
    TARGET_DELTA_SELL = "TARGET_DELTA_SELL"
    TARGET_DELTA_REDUCE = "TARGET_DELTA_REDUCE"
    TARGET_DELTA_EXIT = "TARGET_DELTA_EXIT"
    TARGET_DELTA_HOLD = "TARGET_DELTA_HOLD"
    TRADE_INTENT_READY = "TRADE_INTENT_READY"
    CANDIDATE_ORDER_CONTRACT_READY = "CANDIDATE_ORDER_CONTRACT_READY"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    EXECUTABLE_FIELD_FORBIDDEN = "EXECUTABLE_FIELD_FORBIDDEN"


class TradeIntentPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    min_delta_weight: Decimal = Field(default=Decimal("0.0001"), ge=0, le=1)
    allow_network_calls: bool = False


class TradeIntentLineage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_packet_id: str = Field(min_length=1, max_length=120)
    candidate_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_snapshot_id: str = Field(min_length=1, max_length=100)
    factor_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    target_snapshot_id: str = Field(min_length=1, max_length=120)
    target_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    portfolio_state_snapshot_id: str = Field(min_length=1, max_length=120)
    portfolio_state_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    intent_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    intent_output_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )


class TradeIntentDelta(BaseModel):
    """A safe pre-order delta between target and current portfolio weight."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    strategy_id: str = Field(min_length=1, max_length=100)
    side_hint: TradeIntentSideHint
    current_weight: Decimal = Field(ge=0, le=1)
    target_weight: Decimal = Field(ge=0, le=1)
    weight_delta: Decimal = Field(ge=Decimal("-1"), le=1)
    max_notional_hint: Decimal = Field(ge=0)
    cash_impact_hint: Decimal
    reason_codes: list[TradeIntentReasonCode] = Field(min_length=1, max_length=10)
    source_reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    evidence: dict[str, Any] = Field(default_factory=dict)
    lineage: TradeIntentLineage

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(
        cls,
        value: list[TradeIntentReasonCode],
    ) -> list[TradeIntentReasonCode]:
        return sorted(set(value), key=lambda item: item.value)

    @field_validator("source_reason_codes", "risk_notes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_delta_direction(self) -> "TradeIntentDelta":
        expected = self.target_weight - self.current_weight
        if abs(expected - self.weight_delta) > Decimal("0.0001"):
            raise ValueError("weight_delta must equal target_weight - current_weight")
        if self.side_hint is TradeIntentSideHint.HOLD and self.weight_delta != 0:
            raise ValueError("HOLD intent requires zero weight_delta")
        if self.side_hint is TradeIntentSideHint.BUY and self.weight_delta <= 0:
            raise ValueError("BUY intent requires positive weight_delta")
        if self.side_hint in {
            TradeIntentSideHint.SELL,
            TradeIntentSideHint.REDUCE,
            TradeIntentSideHint.EXIT,
        } and self.weight_delta >= 0:
            raise ValueError("Sell-side intent requires negative weight_delta")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_trade_intent_safe(self.model_dump(mode="json"))


class TradeIntentManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = TRADE_INTENT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: TradeIntentStatus
    target_snapshot_id: str = Field(min_length=1, max_length=120)
    target_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    portfolio_state_snapshot_id: str = Field(min_length=1, max_length=120)
    portfolio_state_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    ai_bridge_status: AIDecisionBridgeStatus
    delta_count: int = Field(ge=0)
    total_abs_weight_delta: Decimal = Field(ge=0, le=1)
    gross_buy_weight_delta: Decimal = Field(ge=0, le=1)
    gross_sell_weight_delta: Decimal = Field(ge=0, le=1)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_counts: dict[str, int]
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Trade intent manifest created_at must be timezone-aware")
        return value


class TradeIntentSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = TRADE_INTENT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: TradeIntentStatus
    deltas: list[TradeIntentDelta]
    lineage: TradeIntentLineage
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: TradeIntentManifest

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Trade intent snapshot created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_snapshot(self) -> "TradeIntentSnapshot":
        if self.status is TradeIntentStatus.PASS:
            if self.errors:
                raise ValueError("PASS trade intent snapshot cannot contain errors")
            if not self.deltas:
                raise ValueError("PASS trade intent snapshot must include deltas")
        if self.lineage.intent_output_fingerprint != self.output_fingerprint:
            raise ValueError("Trade intent lineage output fingerprint mismatch")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Trade intent manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Trade intent manifest output fingerprint mismatch")
        if self.manifest.delta_count != len(self.deltas):
            raise ValueError("Trade intent manifest delta count mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_trade_intent_safe(self.model_dump(mode="json"))


FORBIDDEN_TRADE_INTENT_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|order[_-]?qty|order[_-]?quantity|order[_-]?price|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"account[_-]?no|hashkey|tr[_-]?id)",
    re.IGNORECASE,
)
FORBIDDEN_TRADE_INTENT_RAW_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:trade|intent|broker|kis|response|payload|data)|"
    r"(?:broker|kis|openrouter|glm|qwen)[_-]?raw|raw[_-]?response)",
    re.IGNORECASE,
)


def assert_trade_intent_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw payloads, and executable broker-order fields."""
    _assert_no_forbidden_trade_intent_keys(value, path=path)
    try:
        assert_safe_evidence(value)
    except ValueError as exc:
        message = str(exc)
        if "Raw data field" in message:
            raise ValueError(f"Raw trade-intent field is forbidden: {message}") from exc
        raise


def _assert_no_forbidden_trade_intent_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if FORBIDDEN_TRADE_INTENT_RAW_KEY_RE.search(key_text):
                raise ValueError(f"Raw trade-intent field is forbidden at {path}.{key_text}")
            if FORBIDDEN_TRADE_INTENT_KEY_RE.search(key_text):
                raise ValueError(f"Executable order field is forbidden at {path}.{key_text}")
            _assert_no_forbidden_trade_intent_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_forbidden_trade_intent_keys(item, path=f"{path}[{index}]")
