"""Secret-safe append-only manifest for P6C persistence and replay evidence."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import assert_paper_ledger_safe, paper_fingerprint
from backend.paper_trading.persistence_models import (
    PAPER_PERSISTENCE_SCHEMA_VERSION,
    PaperPersistenceCounts,
    PaperSessionPersistenceReceipt,
    PaperSessionReplayResult,
    PaperSessionReplayStatus,
)


class PaperSessionManifestError(RuntimeError):
    """Raised when P6C manifest evidence cannot be built or appended."""


class PaperSessionManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_id: str = Field(pattern=r"^PSM-[0-9a-f]{24}$")
    schema_version: str = PAPER_PERSISTENCE_SCHEMA_VERSION
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    created_at: datetime
    status: Literal["PASS"] = "PASS"
    persistence_receipt_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    session_replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    ledger_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    pnl_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    counts: PaperPersistenceCounts
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    contains_broker_identifiers: Literal[False] = False
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Paper session manifest time must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_manifest(self) -> "PaperSessionManifest":
        if paper_session_manifest_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Paper session manifest fingerprint mismatch")
        if self.manifest_id != "PSM-" + self.output_fingerprint[:24]:
            raise ValueError("Paper session manifest ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def build_paper_session_manifest(
    *,
    receipt: PaperSessionPersistenceReceipt,
    replay: PaperSessionReplayResult,
    now: datetime,
) -> PaperSessionManifest:
    if replay.status is not PaperSessionReplayStatus.PASS:
        raise PaperSessionManifestError("PAPER_SESSION_REPLAY_NOT_PASS")
    if receipt.paper_session_id != replay.paper_session_id:
        raise PaperSessionManifestError("PAPER_SESSION_MANIFEST_LINEAGE_MISMATCH")
    if receipt.counts != replay.counts:
        raise PaperSessionManifestError("PAPER_SESSION_MANIFEST_COUNT_MISMATCH")
    payload = {
        "paper_session_id": receipt.paper_session_id,
        "created_at": now,
        "status": "PASS",
        "persistence_receipt_fingerprint": receipt.output_fingerprint,
        "session_replay_fingerprint": replay.output_fingerprint,
        "ledger_output_fingerprint": receipt.ledger_output_fingerprint,
        "pnl_output_fingerprint": receipt.pnl_output_fingerprint,
        "reconciliation_output_fingerprint": (
            receipt.reconciliation_output_fingerprint
        ),
        "counts": receipt.counts.model_dump(mode="json"),
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
    }
    output_fingerprint = paper_session_manifest_fingerprint(payload)
    return PaperSessionManifest(
        manifest_id="PSM-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        **payload,
    )


def write_paper_session_manifest(
    path: str | Path,
    manifest: PaperSessionManifest,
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


def paper_session_manifest_fingerprint(
    manifest: PaperSessionManifest | dict[str, Any],
) -> str:
    source = (
        manifest.model_dump(mode="json")
        if isinstance(manifest, BaseModel)
        else dict(manifest)
    )
    payload = _jsonable(source)
    payload.setdefault("schema_version", PAPER_PERSISTENCE_SCHEMA_VERSION)
    payload.pop("manifest_id", None)
    payload.pop("output_fingerprint", None)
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
