"""P6G promotion evidence pack and KIS virtual readiness models.

These models package an already-PASS P6F :class:`PaperReplayBatch` into a
single operator-reviewable evidence artifact and a fail-closed readiness
decision for the *next* step (KIS virtual provisioning review).  Nothing in
this module performs network, OMS, or virtual-account activity, and a READY
decision never enables a live execution flag.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    assert_paper_ledger_safe,
    paper_fingerprint,
)
from backend.paper_trading.replay_batch_models import (
    PromotionStatus,
    ReplayDayScenario,
    ReplayDayStatus,
)


PROMOTION_EVIDENCE_SCHEMA_VERSION = "p6g.v1"

KIS_VIRTUAL_NEXT_STEP = "KIS_VIRTUAL_PROVISIONING_REVIEW"


class ReadinessStatus(StrEnum):
    READY = "READY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    BLOCKED = "BLOCKED"


class WarningSeverity(StrEnum):
    """REVIEW warnings gate to REVIEW_REQUIRED; BLOCKING warnings fail closed."""

    REVIEW = "REVIEW"
    BLOCKING = "BLOCKING"


class EvidenceCriterion(BaseModel):
    """A single auditable check; a pack may only contain satisfied criteria."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=80)
    passed: bool
    detail: str = Field(default="", max_length=200)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Evidence criterion code is required")
        return normalized

    @field_validator("detail")
    @classmethod
    def normalize_detail(cls, value: str) -> str:
        return value.strip()


class EvidenceWarning(BaseModel):
    """An operator-facing advisory; an unresolved warning blocks READY."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1, max_length=80)
    detail: str = Field(default="", max_length=200)
    severity: WarningSeverity = WarningSeverity.REVIEW
    resolved: bool = False

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("Evidence warning code is required")
        return normalized

    @field_validator("detail")
    @classmethod
    def normalize_detail(cls, value: str) -> str:
        return value.strip()


class DayEvidenceRef(BaseModel):
    """Redacted per-day lineage references copied from a P6F day result."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    scenario: ReplayDayScenario
    status: ReplayDayStatus
    paper_session_id: str | None = Field(default=None, pattern=r"^PS-[0-9a-f]{24}$")
    report_id: str | None = Field(default=None, pattern=r"^PDR-[0-9a-f]{24}$")
    report_fingerprint: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    session_replay_id: str | None = Field(default=None, pattern=r"^PSP-[0-9a-f]{24}$")
    session_replay_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    reconciliation_pass: bool = False
    replay_fingerprints_match: bool = False

    @model_validator(mode="after")
    def validate_status(self) -> "DayEvidenceRef":
        if self.status in {ReplayDayStatus.FAIL, ReplayDayStatus.SKIPPED}:
            raise ValueError("Promotion evidence cannot reference a failed day")
        evidence = (
            self.paper_session_id,
            self.report_id,
            self.report_fingerprint,
            self.session_replay_id,
            self.session_replay_fingerprint,
        )
        if self.status is ReplayDayStatus.PASS:
            if any(item is None for item in evidence):
                raise ValueError("PASS day evidence requires complete lineage")
            if not self.reconciliation_pass or not self.replay_fingerprints_match:
                raise ValueError("PASS day evidence requires reconciliation and replay parity")
        else:
            if any(item is not None for item in evidence):
                raise ValueError("Non-PASS day evidence cannot carry session lineage")
            if self.reconciliation_pass or self.replay_fingerprints_match:
                raise ValueError("Non-PASS day evidence cannot claim PASS parity")
        return self


class EvidenceMetricsSummary(BaseModel):
    """Redacted aggregate metrics copied from P6F batch metrics."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    scheduled_day_count: int = Field(ge=2)
    trade_session_count: int = Field(ge=0)
    no_trade_day_count: int = Field(ge=0)
    failure_day_count: Literal[0] = 0
    skipped_day_count: Literal[0] = 0
    compounded_return_rate: Decimal
    max_drawdown_rate: Decimal = Field(ge=0, le=1)
    aggregate_turnover_rate: Decimal = Field(ge=0)
    cost_rate: Decimal = Field(ge=0)
    slippage_rate: Decimal = Field(ge=0)
    risk_guard_block_count: int = Field(ge=0)
    no_trade_ratio: Decimal = Field(ge=0, le=1)
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class PromotionEvidencePack(BaseModel):
    """Operator-reviewable promotion evidence built from a PASS P6F batch."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pack_id: str = Field(pattern=r"^PEP-[0-9a-f]{24}$")
    schema_version: str = PROMOTION_EVIDENCE_SCHEMA_VERSION
    strategy_id: str = Field(min_length=1, max_length=100)
    batch_id: str = Field(pattern=r"^PRB-[0-9a-f]{24}$")
    batch_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    promotion_decision_id: str = Field(pattern=r"^PPG-[0-9a-f]{24}$")
    promotion_status: PromotionStatus
    policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    start_date: date
    end_date: date
    created_at: datetime
    metrics_summary: EvidenceMetricsSummary
    day_evidence: list[DayEvidenceRef] = Field(min_length=2)
    criteria: list[EvidenceCriterion] = Field(min_length=1)
    warnings: list[EvidenceWarning] = Field(default_factory=list)
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Promotion evidence created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_pack(self) -> "PromotionEvidencePack":
        if self.promotion_status is not PromotionStatus.PASS:
            raise ValueError("Promotion evidence pack requires a PASS promotion")
        if any(not item.passed for item in self.criteria):
            raise ValueError("Promotion evidence pack cannot contain a failed criterion")
        codes = [item.code for item in self.criteria]
        if len(codes) != len(set(codes)):
            raise ValueError("Promotion evidence criteria must be unique")
        warning_codes = [item.code for item in self.warnings]
        if len(warning_codes) != len(set(warning_codes)):
            raise ValueError("Promotion evidence warnings must be unique")
        dates = [item.session_date for item in self.day_evidence]
        if dates != sorted(dates) or len(dates) != len(set(dates)):
            raise ValueError("Promotion evidence days must be ordered and unique")
        if self.start_date != dates[0] or self.end_date != dates[-1]:
            raise ValueError("Promotion evidence date range mismatch")
        if self.metrics_summary.scheduled_day_count != len(self.day_evidence):
            raise ValueError("Promotion evidence day count mismatch")
        if promotion_evidence_pack_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Promotion evidence fingerprint mismatch")
        if self.pack_id != "PEP-" + self.output_fingerprint[:24]:
            raise ValueError("Promotion evidence ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))

    def unresolved_warnings(self) -> list[EvidenceWarning]:
        return [item for item in self.warnings if not item.resolved]


class VirtualReadinessDecision(BaseModel):
    """Fail-closed verdict on whether KIS virtual provisioning may be reviewed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    decision_id: str = Field(pattern=r"^PVR-[0-9a-f]{24}$")
    schema_version: str = PROMOTION_EVIDENCE_SCHEMA_VERSION
    pack_id: str = Field(pattern=r"^PEP-[0-9a-f]{24}$")
    pack_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    status: ReadinessStatus
    kis_virtual_allowed: bool
    evaluated_at: datetime
    reason_codes: list[str] = Field(min_length=1)
    next_step: Literal["KIS_VIRTUAL_PROVISIONING_REVIEW"] = KIS_VIRTUAL_NEXT_STEP
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    kis_virtual_call_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("evaluated_at")
    @classmethod
    def validate_evaluated_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Readiness decision time must be timezone-aware")
        return value

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("Readiness decision requires reason codes")
        return normalized

    @model_validator(mode="after")
    def validate_decision(self) -> "VirtualReadinessDecision":
        ready = self.status is ReadinessStatus.READY
        if self.kis_virtual_allowed is not ready:
            raise ValueError("kis_virtual_allowed must track READY status")
        if ready and self.reason_codes != ["VIRTUAL_READINESS_READY"]:
            raise ValueError("READY decision must carry only VIRTUAL_READINESS_READY")
        if not ready and "VIRTUAL_READINESS_READY" in self.reason_codes:
            raise ValueError("Non-READY decision cannot claim VIRTUAL_READINESS_READY")
        if virtual_readiness_decision_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Readiness decision fingerprint mismatch")
        if self.decision_id != "PVR-" + self.output_fingerprint[:24]:
            raise ValueError("Readiness decision ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def promotion_evidence_pack_fingerprint(
    pack: PromotionEvidencePack | dict[str, Any],
) -> str:
    payload = _payload(pack)
    payload.setdefault("schema_version", PROMOTION_EVIDENCE_SCHEMA_VERSION)
    payload.pop("pack_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("created_at", None)
    return paper_fingerprint(payload)


def virtual_readiness_decision_fingerprint(
    decision: VirtualReadinessDecision | dict[str, Any],
) -> str:
    payload = _payload(decision)
    payload.setdefault("schema_version", PROMOTION_EVIDENCE_SCHEMA_VERSION)
    payload.pop("decision_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("evaluated_at", None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="json") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
