"""P3-T04 Candidate Evidence Assembly models.

Structured evidence combining factor scores, regime classification,
and universe metadata with lineage fingerprints from all upstream stages.
Schema is compatible with Target Weight and AI Decision Bridge inputs.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


EVIDENCE_SCHEMA_VERSION = "p3t04.v1"


class EvidenceStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class EvidenceSignal(StrEnum):
    VALID = "VALID"
    NO_TRADE = "NO_TRADE"


class EvidenceReasonCode(StrEnum):
    UNIVERSE_NOT_PASS = "UNIVERSE_NOT_PASS"
    FACTOR_NOT_PASS = "FACTOR_NOT_PASS"
    REGIME_NOT_PASS = "REGIME_NOT_PASS"
    LINEAGE_MISSING = "LINEAGE_MISSING"
    LINEAGE_FINGERPRINT_MISMATCH = "LINEAGE_FINGERPRINT_MISMATCH"
    NO_CANDIDATES = "NO_CANDIDATES"
    UPSTREAM_NETWORK_CALLS_NOT_ZERO = "UPSTREAM_NETWORK_CALLS_NOT_ZERO"
    EVIDENCE_ASSEMBLED = "EVIDENCE_ASSEMBLED"
    SECRET_OR_RAW_DATA_PRESENT = "SECRET_OR_RAW_DATA_PRESENT"


class EvidenceLineage(BaseModel):
    """Lineage fingerprints from all upstream stages.

    Carries universe and factor fingerprints that are compatible with
    downstream TargetWeightLineage and AIDecisionInputPacket schemas.
    """

    model_config = ConfigDict(extra="forbid")

    universe_snapshot_id: str = Field(min_length=1, max_length=100)
    universe_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    factor_snapshot_id: str = Field(min_length=1, max_length=100)
    factor_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    regime_snapshot_id: str | None = Field(default=None, min_length=1, max_length=100)
    regime_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )
    evidence_output_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )


class RegimeEvidence(BaseModel):
    """Market regime classification evidence."""

    model_config = ConfigDict(extra="forbid")

    regime: str = Field(min_length=1, max_length=20)
    regime_score: Decimal = Field(ge=Decimal("-1"), le=Decimal("1"))
    reason_codes: list[str] = Field(min_length=1, max_length=10)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class FactorScoreEvidence(BaseModel):
    """Factor score evidence for a single candidate."""

    model_config = ConfigDict(extra="forbid")

    factor_name: str = Field(min_length=1, max_length=50)
    score: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    reason_codes: list[str] = Field(default_factory=list, max_length=10)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @field_validator("reason_codes")
    @classmethod
    def unique_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class UniverseMemberEvidence(BaseModel):
    """Universe metadata for a candidate."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    market: str = Field(min_length=1, max_length=20)
    close_price: Decimal | None = Field(default=None, gt=0)
    trading_value: Decimal | None = Field(default=None, ge=0)
    risk_tags: list[str] = Field(default_factory=list)

    @field_validator("risk_tags")
    @classmethod
    def unique_risk_tags(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class CandidateEvidence(BaseModel):
    """Structured evidence for a single candidate.

    Combines factor scores, regime classification, and universe metadata
    with lineage fingerprints from all upstream stages. Compatible with
    Target Weight and AI Decision Bridge input schemas.
    """

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    name: str = Field(min_length=1, max_length=200)
    strategy_id: str = Field(min_length=1, max_length=100)
    rank: int = Field(ge=1)
    composite_score: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))
    factor_scores: list[FactorScoreEvidence] = Field(min_length=1)
    regime: RegimeEvidence
    universe_member: UniverseMemberEvidence
    reason_codes: list[str] = Field(min_length=1, max_length=20)
    risk_notes: list[str] = Field(default_factory=list, max_length=10)
    evidence: dict[str, Any] = Field(default_factory=dict)
    lineage: EvidenceLineage

    @field_validator("reason_codes", "risk_notes")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class EvidenceAssemblyResult(BaseModel):
    """Result of evidence assembly with fail-closed signal.

    Signal is VALID when candidates are successfully assembled with
    complete lineage. Signal is NO_TRADE when upstream lineage is
    missing or evidence is incomplete.
    """

    model_config = ConfigDict(extra="forbid")

    signal: EvidenceSignal
    status: EvidenceStatus
    candidates: list[CandidateEvidence] = Field(default_factory=list)
    regime: RegimeEvidence | None = None
    lineage: EvidenceLineage | None = None
    reason: str | None = None
    reason_codes: list[EvidenceReasonCode] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    output_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    network_calls: int = Field(default=0, ge=0)
    assembled_at: datetime

    @field_validator("assembled_at")
    @classmethod
    def validate_assembled_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("assembled_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_result(self) -> "EvidenceAssemblyResult":
        if self.signal is EvidenceSignal.VALID:
            if not self.candidates:
                raise ValueError("VALID signal requires at least one candidate")
            if self.lineage is None:
                raise ValueError("VALID signal requires lineage")
            if self.output_fingerprint is None:
                raise ValueError("VALID signal requires output_fingerprint")
        if self.signal is EvidenceSignal.NO_TRADE and not self.reason:
            raise ValueError("NO_TRADE signal requires a reason")
        if self.network_calls != 0:
            raise ValueError("Network calls are forbidden in evidence assembly")
        return self
