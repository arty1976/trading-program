"""P5I CandidateOrderBuilder/RiskGuard preflight schemas.

The P5I boundary may call CandidateOrderBuilder internally, but it persists
only sanitized preflight evidence. Executable order fields stay inside the
CandidateOrderBuilder/RiskGuard call boundary and are never serialized here.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.ai.candidate_evidence_models import assert_safe_evidence
from backend.risk.risk_result import RiskStatus
from backend.trading.trade_intent_models import TradeIntentLineage, TradeIntentSideHint


CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION = "p5i.v1"


class CandidateOrderPreflightStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class CandidateOrderPreflightReasonCode(StrEnum):
    TRADE_INTENT_NOT_PASS = "TRADE_INTENT_NOT_PASS"
    LINEAGE_MISMATCH = "LINEAGE_MISMATCH"
    UPSTREAM_NETWORK_CALLS_NOT_ZERO = "UPSTREAM_NETWORK_CALLS_NOT_ZERO"
    CANDIDATE_BUILD_BLOCKED = "CANDIDATE_BUILD_BLOCKED"
    RISK_GUARD_FAIL = "RISK_GUARD_FAIL"
    RISK_GUARD_WARN_REVIEW_REQUIRED = "RISK_GUARD_WARN_REVIEW_REQUIRED"
    RISK_GUARD_WARN_LIVE_AUTO_BLOCKED = "RISK_GUARD_WARN_LIVE_AUTO_BLOCKED"
    PREFLIGHT_PASS = "PREFLIGHT_PASS"
    OMS_SUBMIT_FORBIDDEN = "OMS_SUBMIT_FORBIDDEN"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    EXECUTABLE_FIELD_FORBIDDEN = "EXECUTABLE_FIELD_FORBIDDEN"


class CandidateOrderPreflightPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    block_warn_modes: tuple[str, ...] = ("live_auto",)
    allow_network_calls: bool = False
    allow_oms_submit: bool = False

    @field_validator("block_warn_modes")
    @classmethod
    def normalize_block_warn_modes(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(sorted({item.strip().lower() for item in value if item.strip()}))


class CandidateOrderPreflightMarketInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    close_price_krw: Decimal = Field(gt=0)
    avg_trading_value_20d_krw: Decimal = Field(gt=0)
    bid_ask_spread_pct: Decimal = Field(default=Decimal("0.001"), ge=0, le=1)
    volatility_20d: Decimal = Field(default=Decimal("0.01"), ge=0, le=1)
    market_regime: str = Field(default="risk_on", min_length=1, max_length=60)

    @field_validator("market_regime")
    @classmethod
    def normalize_market_regime(cls, value: str) -> str:
        return value.strip().lower()


class CandidateOrderPreflightLineage(BaseModel):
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
    intent_snapshot_id: str = Field(min_length=1, max_length=120)
    intent_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    preflight_snapshot_id: str | None = Field(default=None, min_length=1, max_length=120)
    preflight_output_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )


class CandidateOrderPreflightEvidence(BaseModel):
    """Sanitized evidence about the internal builder and RiskGuard result."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)
    side_hint: TradeIntentSideHint
    target_weight: Decimal = Field(ge=0, le=1)
    current_weight: Decimal = Field(ge=0, le=1)
    weight_delta: Decimal = Field(ge=Decimal("-1"), le=1)
    builder_status: Literal["PASS", "BLOCKED"]
    builder_notional_hint_krw: Decimal = Field(ge=0)
    builder_output_redacted: bool = True
    risk_guard_status: RiskStatus | None = None
    risk_guard_allowed: bool = False
    risk_guard_score: Decimal = Field(default=Decimal("0"), ge=0)
    violation_codes: list[str] = Field(default_factory=list, max_length=20)
    warnings: list[str] = Field(default_factory=list, max_length=20)
    reason_codes: list[CandidateOrderPreflightReasonCode] = Field(min_length=1)
    next_stage_allowed: bool = False
    oms_submit_allowed: bool = False
    lineage: CandidateOrderPreflightLineage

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
    def validate_submit_forbidden(self) -> "CandidateOrderPreflightEvidence":
        if self.oms_submit_allowed:
            raise ValueError("OMS submit must remain forbidden at P5I")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_candidate_order_preflight_safe(self.model_dump(mode="json"))


class CandidateOrderPreflightManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateOrderPreflightStatus
    trade_intent_snapshot_id: str = Field(min_length=1, max_length=120)
    trade_intent_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_guard_status: RiskStatus | None = None
    evidence_count: int = Field(ge=0)
    reason_counts: dict[str, int]
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    policy: dict[str, Any]
    network_calls: int = Field(default=0, ge=0)
    oms_submit_attempted: bool = False

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Preflight manifest created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_submit_forbidden(self) -> "CandidateOrderPreflightManifest":
        if self.oms_submit_attempted:
            raise ValueError("OMS submit attempts are forbidden at P5I")
        return self


class CandidateOrderPreflightSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    snapshot_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_ORDER_PREFLIGHT_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateOrderPreflightStatus
    evidence: list[CandidateOrderPreflightEvidence]
    lineage: CandidateOrderPreflightLineage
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
        if self.lineage.preflight_output_fingerprint != self.output_fingerprint:
            raise ValueError("Preflight lineage output fingerprint mismatch")
        if self.manifest.snapshot_id != self.snapshot_id:
            raise ValueError("Preflight manifest snapshot_id mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Preflight manifest output fingerprint mismatch")
        if self.manifest.evidence_count != len(self.evidence):
            raise ValueError("Preflight manifest evidence count mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_candidate_order_preflight_safe(self.model_dump(mode="json"))


FORBIDDEN_PREFLIGHT_KEY_RE = re.compile(
    r"(?:^quantity$|^qty$|^price$|order[_-]?(?:qty|quantity|price|value|id)|"
    r"limit[_-]?price|market[_-]?order|broker[_-]?order[_-]?id|"
    r"account[_-]?no|hashkey|tr[_-]?id|client[_-]?order[_-]?id)",
    re.IGNORECASE,
)
FORBIDDEN_PREFLIGHT_RAW_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:candidate|broker|kis|risk|response|payload|data)|"
    r"(?:broker|kis|openrouter|glm|qwen)[_-]?raw|raw[_-]?response)",
    re.IGNORECASE,
)


def assert_candidate_order_preflight_safe(value: Any, *, path: str = "root") -> None:
    """Reject secrets, raw payloads, and executable builder output fields."""
    _assert_no_forbidden_preflight_keys(value, path=path)
    try:
        assert_safe_evidence(value)
    except ValueError as exc:
        message = str(exc)
        if "Raw data field" in message:
            raise ValueError(f"Raw preflight field is forbidden: {message}") from exc
        raise


def _assert_no_forbidden_preflight_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if key_text.startswith("max_"):
                _assert_no_forbidden_preflight_keys(item, path=f"{path}.{key_text}")
                continue
            if FORBIDDEN_PREFLIGHT_RAW_KEY_RE.search(key_text):
                raise ValueError(f"Raw preflight field is forbidden at {path}.{key_text}")
            if FORBIDDEN_PREFLIGHT_KEY_RE.search(key_text):
                raise ValueError(f"Executable field is forbidden at {path}.{key_text}")
            _assert_no_forbidden_preflight_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_forbidden_preflight_keys(item, path=f"{path}[{index}]")


def preflight_lineage_from_trade_intent(
    lineage: TradeIntentLineage,
    *,
    preflight_snapshot_id: str,
) -> CandidateOrderPreflightLineage:
    if lineage.intent_snapshot_id is None or lineage.intent_output_fingerprint is None:
        raise ValueError("Trade intent lineage is incomplete")
    return CandidateOrderPreflightLineage(
        candidate_packet_id=lineage.candidate_packet_id,
        candidate_output_fingerprint=lineage.candidate_output_fingerprint,
        universe_snapshot_id=lineage.universe_snapshot_id,
        universe_output_fingerprint=lineage.universe_output_fingerprint,
        factor_snapshot_id=lineage.factor_snapshot_id,
        factor_output_fingerprint=lineage.factor_output_fingerprint,
        target_snapshot_id=lineage.target_snapshot_id,
        target_output_fingerprint=lineage.target_output_fingerprint,
        portfolio_state_snapshot_id=lineage.portfolio_state_snapshot_id,
        portfolio_state_output_fingerprint=lineage.portfolio_state_output_fingerprint,
        intent_snapshot_id=lineage.intent_snapshot_id,
        intent_output_fingerprint=lineage.intent_output_fingerprint,
        preflight_snapshot_id=preflight_snapshot_id,
    )
