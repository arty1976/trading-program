"""P6E paper trading session orchestrator models and evidence schemas."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import assert_paper_ledger_safe, paper_fingerprint


PAPER_ORCHESTRATOR_SCHEMA_VERSION = "p6e.v1"

# Ordered list of pipeline stage names
ORCHESTRATOR_STAGE_NAMES = [
    "P5J_DRY_RUN",
    "P6A_LEDGER_FILL",
    "P6B_RECONCILIATION",
    "P6C_PERSISTENCE",
    "P6D_REPORT",
]


class OrchestratorStageStatus(StrEnum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    SKIPPED = "SKIPPED"


class OrchestratorStageResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: str = Field(min_length=1, max_length=80)
    status: OrchestratorStageStatus
    reason_codes: list[str] = Field(default_factory=list)
    detail: str = Field(default="", max_length=500)

    @field_validator("reason_codes")
    @classmethod
    def normalize_reason_codes(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().upper() for item in value if item.strip()})


class PaperDaySessionPolicy(BaseModel):
    """Idempotency and abort policy for a paper trading day session."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    allow_warn_continue: Literal[False] = False
    """WARN continuation is forbidden; every non-PASS stage aborts downstream."""

    idempotent_rerun: bool = True
    """If True, re-running identical deterministic evidence is accepted."""

    network_calls_allowed: Literal[0] = 0
    oms_submit_allowed: Literal[False] = False
    broker_identifiers_allowed: Literal[False] = False


class PaperDaySessionInput(BaseModel):
    """Immutable fixture-based input for one paper trading day session."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    session_date: date
    strategy_id: str = Field(min_length=1, max_length=100)
    starting_cash_krw: Decimal = Field(gt=0)
    p5j_run_id: str = Field(min_length=1, max_length=160)
    """Unique run ID from P5J dry-run; used for lineage tracing."""

    policy: PaperDaySessionPolicy = Field(default_factory=PaperDaySessionPolicy)

    @field_validator("starting_cash_krw")
    @classmethod
    def validate_cash(cls, value: Decimal) -> Decimal:
        if value <= 0:
            raise ValueError("starting_cash_krw must be positive")
        return value


class PaperDaySessionManifest(BaseModel):
    """Session-level manifest produced after all orchestrator stages complete."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_id: str = Field(pattern=r"^PDSM-[0-9a-f]{24}$")
    schema_version: str = PAPER_ORCHESTRATOR_SCHEMA_VERSION
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    session_date: date
    strategy_id: str = Field(min_length=1, max_length=100)
    p5j_run_id: str = Field(min_length=1, max_length=160)
    status: Literal["PASS"] = "PASS"
    stages: list[OrchestratorStageResult]
    report_id: str = Field(pattern=r"^PDR-[0-9a-f]{24}$")
    report_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    persistence_receipt_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: datetime
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("PaperDaySessionManifest created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_manifest(self) -> "PaperDaySessionManifest":
        if [stage.stage for stage in self.stages] != ORCHESTRATOR_STAGE_NAMES:
            raise ValueError("PaperDaySessionManifest stages must be complete and ordered")
        if any(stage.status is not OrchestratorStageStatus.PASS for stage in self.stages):
            raise ValueError("PASS PaperDaySessionManifest requires all stages to PASS")
        expected = _day_session_manifest_fingerprint(self)
        if expected != self.output_fingerprint:
            raise ValueError("PaperDaySessionManifest fingerprint mismatch")
        if self.manifest_id != "PDSM-" + self.output_fingerprint[:24]:
            raise ValueError("PaperDaySessionManifest ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def _day_session_manifest_fingerprint(
    manifest: "PaperDaySessionManifest | dict[str, Any]",
) -> str:
    source = (
        manifest.model_dump(mode="json")
        if isinstance(manifest, BaseModel)
        else dict(manifest)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_ORCHESTRATOR_SCHEMA_VERSION)
    payload.pop("manifest_id", None)
    payload.pop("output_fingerprint", None)
    return paper_fingerprint(payload)


def build_day_session_manifest(
    *,
    paper_session_id: str,
    session_date: date,
    strategy_id: str,
    p5j_run_id: str,
    stages: list[OrchestratorStageResult],
    report_id: str,
    report_fingerprint: str,
    persistence_receipt_fingerprint: str,
    session_replay_fingerprint: str,
    ledger_output_fingerprint: str,
    now: datetime,
) -> PaperDaySessionManifest:
    """Build a deterministic, secret-safe session manifest after all stages pass."""
    if [stage.stage for stage in stages] != ORCHESTRATOR_STAGE_NAMES:
        raise ValueError("Cannot build manifest: stages are incomplete or out of order")
    if any(stage.status is not OrchestratorStageStatus.PASS for stage in stages):
        raise ValueError("Cannot build manifest: one or more stages did not PASS")
    payload: dict[str, Any] = {
        "paper_session_id": paper_session_id,
        "session_date": session_date,
        "strategy_id": strategy_id,
        "p5j_run_id": p5j_run_id,
        "status": "PASS",
        "stages": [s.model_dump(mode="json") for s in stages],
        "report_id": report_id,
        "report_fingerprint": report_fingerprint,
        "persistence_receipt_fingerprint": persistence_receipt_fingerprint,
        "session_replay_fingerprint": session_replay_fingerprint,
        "ledger_output_fingerprint": ledger_output_fingerprint,
        "created_at": now,
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
    }
    output_fingerprint = _day_session_manifest_fingerprint(payload)
    return PaperDaySessionManifest(
        manifest_id="PDSM-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )


def _jsonable(value: Any) -> Any:
    from datetime import date, datetime
    from decimal import Decimal

    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
