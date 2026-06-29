"""Append-only secret-safe manifest for P6D paper performance reports."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import assert_paper_ledger_safe, paper_fingerprint
from backend.paper_trading.report_contracts import assert_paper_daily_report_pass
from backend.paper_trading.report_models import (
    PAPER_REPORT_SCHEMA_VERSION,
    PaperDailyReport,
)


class PaperReportManifestError(RuntimeError):
    """Raised when paper report evidence cannot be exported safely."""


class PaperReportManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_id: str = Field(pattern=r"^PRM-[0-9a-f]{24}$")
    schema_version: str = PAPER_REPORT_SCHEMA_VERSION
    report_id: str = Field(pattern=r"^PDR-[0-9a-f]{24}$")
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    as_of_date: date
    created_at: datetime
    status: Literal["PASS"] = "PASS"
    report_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    metrics_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper report manifest time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_manifest(self) -> "PaperReportManifest":
        if paper_report_manifest_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper report manifest fingerprint mismatch")
        if self.manifest_id != "PRM-" + self.output_fingerprint[:24]:
            raise ValueError("Paper report manifest ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def build_paper_report_manifest(
    *,
    report: PaperDailyReport,
    now: datetime,
) -> PaperReportManifest:
    try:
        assert_paper_daily_report_pass(report)
    except Exception as exc:
        raise PaperReportManifestError("PAPER_DAILY_REPORT_NOT_PASS") from exc
    payload = {
        "report_id": report.report_id,
        "paper_session_id": report.paper_session_id,
        "as_of_date": report.as_of_date,
        "created_at": now,
        "status": "PASS",
        "report_output_fingerprint": report.output_fingerprint,
        "metrics_fingerprint": paper_fingerprint(
            report.metrics.model_dump(mode="json")
        ),
        "ledger_output_fingerprint": report.ledger_output_fingerprint,
        "reconciliation_output_fingerprint": (
            report.reconciliation_output_fingerprint
        ),
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
    }
    output_fingerprint = paper_report_manifest_fingerprint(payload)
    return PaperReportManifest(
        manifest_id="PRM-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )


def write_paper_report_manifest(
    path: str | Path,
    manifest: PaperReportManifest,
) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(
        manifest.model_dump(mode="json"),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target


def paper_report_manifest_fingerprint(
    manifest: PaperReportManifest | dict[str, Any],
) -> str:
    source = (
        manifest.model_dump(mode="json")
        if isinstance(manifest, BaseModel)
        else dict(manifest)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_REPORT_SCHEMA_VERSION)
    for key in ("manifest_id", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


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
