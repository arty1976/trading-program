"""P5J paper-trading end-to-end dry-run evidence models."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PAPER_E2E_SCHEMA_VERSION = "p5j.v1"


class PaperE2EStatus(StrEnum):
    PASS = "PASS"
    BLOCKED = "BLOCKED"
    FAIL = "FAIL"


class PaperE2EStepStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"


class PaperE2EStepName(StrEnum):
    COLLECTORS = "P5A_COLLECTORS"
    UNIVERSE = "P5B_UNIVERSE"
    FACTOR_REGIME = "P5C_FACTOR_REGIME"
    CANDIDATE_EVIDENCE = "P5D_CANDIDATE_EVIDENCE"
    TARGET_WEIGHT = "P5E_TARGET_WEIGHT"
    AI_DECISION_BRIDGE = "P5F_AI_DECISION_BRIDGE"
    PORTFOLIO_STATE = "P5G_PORTFOLIO_STATE"
    TRADE_INTENT = "P5H_TRADE_INTENT"
    CANDIDATE_ORDER_PREFLIGHT = "P5I_CANDIDATE_ORDER_PREFLIGHT"
    APPROVAL_GATE = "APPROVAL_GATE"
    OMS_SUBMIT = "OMS_SUBMIT"


EXECUTED_STAGE_ORDER = (
    PaperE2EStepName.COLLECTORS,
    PaperE2EStepName.UNIVERSE,
    PaperE2EStepName.FACTOR_REGIME,
    PaperE2EStepName.CANDIDATE_EVIDENCE,
    PaperE2EStepName.TARGET_WEIGHT,
    PaperE2EStepName.AI_DECISION_BRIDGE,
    PaperE2EStepName.PORTFOLIO_STATE,
    PaperE2EStepName.TRADE_INTENT,
    PaperE2EStepName.CANDIDATE_ORDER_PREFLIGHT,
)
TERMINAL_STAGE_ORDER = (
    PaperE2EStepName.APPROVAL_GATE,
    PaperE2EStepName.OMS_SUBMIT,
)
ALL_STAGE_ORDER = (*EXECUTED_STAGE_ORDER, *TERMINAL_STAGE_ORDER)


class PaperE2ERunRequest(BaseModel):
    """Deterministic fixture-only request for one P5J run."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    as_of_date: date = date(2026, 6, 22)
    now: datetime = datetime.fromisoformat("2026-06-22T16:30:00+09:00")
    strategy_id: str = Field(default="paper-e2e-v1", min_length=1, max_length=100)
    trading_mode: Literal["dry_run"] = "dry_run"
    daily_target_date: date | None = None
    bid_ask_spread_pct: Decimal = Field(default=Decimal("0.001"), ge=0, le=1)
    market_volatility: Decimal = Field(default=Decimal("0.015"), ge=0, le=1)

    @field_validator("now")
    @classmethod
    def validate_now(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("P5J now must be timezone-aware")
        return value


class PaperE2EStepEvidence(BaseModel):
    """Sanitized stage evidence; no raw payload or executable order fields."""

    model_config = ConfigDict(extra="forbid")

    stage: PaperE2EStepName
    status: PaperE2EStepStatus
    executed: bool
    input_fingerprints: dict[str, str] = Field(default_factory=dict)
    output_fingerprint: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    network_calls: int = Field(default=0, ge=0)
    downstream_allowed: bool = False
    reason_codes: list[str] = Field(default_factory=list)
    warning_count: int = Field(default=0, ge=0)
    error_count: int = Field(default=0, ge=0)

    @field_validator("input_fingerprints")
    @classmethod
    def validate_input_fingerprints(cls, value: dict[str, str]) -> dict[str, str]:
        for name, fingerprint in value.items():
            if not name.strip():
                raise ValueError("P5J lineage input name cannot be empty")
            if len(fingerprint) != 64 or any(ch not in "0123456789abcdef" for ch in fingerprint):
                raise ValueError("P5J lineage fingerprints must be lowercase SHA-256")
        return dict(sorted(value.items()))

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})

    @model_validator(mode="after")
    def validate_stage_evidence(self) -> "PaperE2EStepEvidence":
        if self.status is PaperE2EStepStatus.PASS:
            if not self.executed or self.output_fingerprint is None:
                raise ValueError("PASS P5J stage requires execution and output fingerprint")
            if self.error_count:
                raise ValueError("PASS P5J stage cannot contain errors")
        if not self.executed and self.status is not PaperE2EStepStatus.BLOCKED:
            raise ValueError("Unexecuted P5J stage must be BLOCKED")
        if self.network_calls != 0:
            self.downstream_allowed = False
        return self


class PaperE2ELineageLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stage: PaperE2EStepName
    input_fingerprints: dict[str, str] = Field(default_factory=dict)
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("input_fingerprints")
    @classmethod
    def sort_inputs(cls, value: dict[str, str]) -> dict[str, str]:
        return dict(sorted(value.items()))


class PaperE2ELineage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    links: list[PaperE2ELineageLink]
    lineage_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_unique_ordered_links(self) -> "PaperE2ELineage":
        stages = [link.stage for link in self.links]
        expected = list(EXECUTED_STAGE_ORDER[: len(stages)])
        if stages != expected:
            raise ValueError("P5J lineage links must be an ordered stage prefix")
        return self


class PaperE2ESafetyEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    trading_mode: Literal["dry_run"] = "dry_run"
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    approval_gate_called: Literal[False] = False
    approval_gate_status: Literal["DRY_RUN_BLOCKED"] = "DRY_RUN_BLOCKED"
    oms_submit_attempted: Literal[False] = False
    order_fields_redacted: Literal[True] = True
    external_network_calls: dict[str, int] = Field(
        default_factory=lambda: {
            "KRX": 0,
            "DART": 0,
            "KIS": 0,
            "OPENROUTER": 0,
            "TELEGRAM": 0,
            "OMS": 0,
        }
    )

    @field_validator("external_network_calls")
    @classmethod
    def validate_network_calls(cls, value: dict[str, int]) -> dict[str, int]:
        required = {"KRX", "DART", "KIS", "OPENROUTER", "TELEGRAM", "OMS"}
        normalized = {str(key).upper(): int(count) for key, count in value.items()}
        if set(normalized) != required or any(normalized.values()):
            raise ValueError("P5J external network calls must all be present and zero")
        return dict(sorted(normalized.items()))


class RedactedPreflightSummary(BaseModel):
    """External P5I result with internal quantity and price omitted."""

    model_config = ConfigDict(extra="forbid")

    symbol: str = Field(pattern=r"^\d{6}$")
    strategy_id: str = Field(min_length=1, max_length=100)
    side_hint: str = Field(min_length=1, max_length=20)
    risk_guard_status: str = Field(min_length=1, max_length=20)
    risk_guard_allowed: bool
    risk_guard_score: Decimal = Field(ge=0)
    builder_notional_hint_krw: Decimal = Field(gt=0)
    preflight_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    summary_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason_codes: list[str] = Field(min_length=1)
    builder_output_redacted: Literal[True] = True
    executable_order_fields_present: Literal[False] = False

    @model_validator(mode="after")
    def validate_summary_fingerprint(self) -> "RedactedPreflightSummary":
        if redacted_preflight_fingerprint(self) != self.summary_fingerprint:
            raise ValueError("Redacted preflight summary fingerprint mismatch")
        return self


class PaperE2EManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=160)
    schema_version: str = PAPER_E2E_SCHEMA_VERSION
    as_of_date: date
    created_at: datetime
    status: PaperE2EStatus
    steps: list[PaperE2EStepEvidence]
    lineage: PaperE2ELineage
    safety: PaperE2ESafetyEvidence
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("P5J manifest created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_step_order(self) -> "PaperE2EManifest":
        if [step.stage for step in self.steps] != list(ALL_STAGE_ORDER):
            raise ValueError("P5J manifest must contain every stage in contract order")
        if self.status is PaperE2EStatus.PASS and self.errors:
            raise ValueError("PASS P5J manifest cannot contain errors")
        return self


class PaperE2ERunResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: PaperE2EManifest
    redacted_preflight: RedactedPreflightSummary | None = None

    def model_post_init(self, __context: Any) -> None:
        if self.manifest.status is PaperE2EStatus.PASS and self.redacted_preflight is None:
            raise ValueError("PASS P5J result requires redacted preflight evidence")


def redacted_preflight_fingerprint(value: Any) -> str:
    if hasattr(value, "model_dump"):
        payload = value.model_dump(mode="json", exclude={"summary_fingerprint"})
    else:
        payload = dict(value)
        payload.pop("summary_fingerprint", None)
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
