"""P5D Qwen candidate evidence packet schemas."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.data.collector_manifest import assert_secret_free
from backend.data.factor_models import FactorName, MarketRegime


CANDIDATE_EVIDENCE_SCHEMA_VERSION = "p5d.v1"
AI_DECISION_SCHEMA_ID = "docs/schemas/ai_decision.schema.json"


class CandidateEvidenceStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class CandidateEvidenceBlockCode(StrEnum):
    UNIVERSE_NOT_PASS = "UNIVERSE_NOT_PASS"
    FACTOR_NOT_PASS = "FACTOR_NOT_PASS"
    MARKET_REGIME_CRISIS = "MARKET_REGIME_CRISIS"
    NO_CANDIDATES = "NO_CANDIDATES"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"
    AI_DECISION_CONTRACT_MISMATCH = "AI_DECISION_CONTRACT_MISMATCH"


FORBIDDEN_RAW_KEY_RE = re.compile(
    r"(?:^raw$|raw[_-]?(?:collector|qwen|response|payload|data)|"
    r"(?:collector|qwen)[_-]?raw)",
    re.IGNORECASE,
)


class LineageFingerprint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_snapshot_id: str = Field(min_length=1, max_length=100)
    factor_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    packet_output_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )


class MarketRegimeContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    regime: MarketRegime
    regime_score: Decimal = Field(ge=-1, le=1)
    reason_codes: list[str] = Field(min_length=1)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    def model_post_init(self, __context: Any) -> None:
        assert_safe_evidence(self.model_dump(mode="json"))


class CandidateEvidenceItem(BaseModel):
    """One Qwen-readable candidate evidence row; not an order intent."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    strategy_id: str = Field(min_length=1, max_length=100)
    rank: int = Field(ge=1)
    composite_score: Decimal = Field(ge=0, le=1)
    factor_scores: dict[FactorName, Decimal]
    reason_codes: list[str] = Field(min_length=1, max_length=10)
    risk_notes: list[str] = Field(min_length=1, max_length=10)
    invalidate_if: list[str] = Field(default_factory=list, max_length=10)
    regime_context: MarketRegimeContext
    evidence: dict[str, Any] = Field(default_factory=dict)
    lineage: LineageFingerprint

    @field_validator("reason_codes", "risk_notes", "invalidate_if")
    @classmethod
    def normalize_code_list(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_factor_coverage(self) -> "CandidateEvidenceItem":
        missing = set(FactorName) - set(self.factor_scores)
        if missing:
            missing_names = sorted(item.value for item in missing)
            raise ValueError(f"Candidate evidence missing factors: {missing_names}")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_safe_evidence(self.model_dump(mode="json"))


class QwenDecisionInput(BaseModel):
    """Safe evidence JSON intended for Qwen; never an order instruction."""

    model_config = ConfigDict(extra="forbid")

    input_id: str = Field(min_length=1, max_length=120)
    packet_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_EVIDENCE_SCHEMA_VERSION
    purpose: Literal["QWEN_DECISION_EVIDENCE"] = "QWEN_DECISION_EVIDENCE"
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    candidate: CandidateEvidenceItem
    market_regime: MarketRegimeContext
    lineage: LineageFingerprint
    output_contract: dict[str, Any]
    instructions: list[str] = Field(min_length=1)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Qwen decision input created_at must be timezone-aware")
        return value

    def model_post_init(self, __context: Any) -> None:
        assert_safe_evidence(self.model_dump(mode="json"))


class CandidateEvidenceManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_EVIDENCE_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateEvidenceStatus
    item_count: int = Field(ge=0)
    qwen_input_count: int = Field(ge=0)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    lineage: LineageFingerprint
    reason_counts: dict[str, int]
    market_regime: MarketRegime
    network_calls: int = Field(default=0, ge=0)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Candidate evidence manifest created_at must be timezone-aware")
        return value


class CandidateEvidencePacket(BaseModel):
    model_config = ConfigDict(extra="forbid")

    packet_id: str = Field(min_length=1, max_length=120)
    schema_version: str = CANDIDATE_EVIDENCE_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    as_of_date: date
    created_at: datetime
    status: CandidateEvidenceStatus
    items: list[CandidateEvidenceItem]
    qwen_inputs: list[QwenDecisionInput]
    market_regime: MarketRegimeContext
    lineage: LineageFingerprint
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest: CandidateEvidenceManifest

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Candidate evidence packet created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_packet(self) -> "CandidateEvidencePacket":
        if self.status is CandidateEvidenceStatus.PASS:
            if self.errors:
                raise ValueError("PASS candidate evidence packet cannot contain errors")
            if not self.items:
                raise ValueError("PASS candidate evidence packet must include items")
            if len(self.qwen_inputs) != len(self.items):
                raise ValueError("Qwen input count must match item count")
        if self.lineage.packet_output_fingerprint != self.output_fingerprint:
            raise ValueError("Packet lineage output fingerprint mismatch")
        if self.manifest.output_fingerprint != self.output_fingerprint:
            raise ValueError("Manifest output fingerprint mismatch")
        if self.manifest.item_count != len(self.items):
            raise ValueError("Manifest item count mismatch")
        if self.manifest.qwen_input_count != len(self.qwen_inputs):
            raise ValueError("Manifest Qwen input count mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_safe_evidence(self.model_dump(mode="json"))


def assert_safe_evidence(value: Any, *, path: str = "root") -> None:
    """Reject secrets and raw upstream/downstream payloads before Qwen exposure."""
    assert_secret_free(value)
    _assert_no_raw_keys(value, path=path)


def _assert_no_raw_keys(value: Any, *, path: str) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if FORBIDDEN_RAW_KEY_RE.search(key_text):
                raise ValueError(f"Raw data field is forbidden at {path}.{key_text}")
            _assert_no_raw_keys(item, path=f"{path}.{key_text}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _assert_no_raw_keys(item, path=f"{path}[{index}]")
