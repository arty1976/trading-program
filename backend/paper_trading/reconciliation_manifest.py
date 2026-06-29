"""Secret-safe P6B reconciliation manifest and append-only export."""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    assert_paper_ledger_safe,
    paper_fingerprint,
)
from backend.paper_trading.reconciliation_models import (
    PAPER_RECONCILIATION_SCHEMA_VERSION,
    PaperReconciliationResult,
    ReconciliationStatus,
    reconciliation_result_fingerprint,
)


class PaperReconciliationManifestError(RuntimeError):
    """Raised when reconciliation evidence lineage is invalid."""


class PaperReconciliationManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    manifest_id: str = Field(pattern=r"^RCM-[0-9a-f]{24}$")
    schema_version: str = PAPER_RECONCILIATION_SCHEMA_VERSION
    ledger_id: str = Field(pattern=r"^PL-[0-9a-f]{24}$")
    created_at: datetime
    status: ReconciliationStatus
    source_ledger_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_pnl_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    invariant_audit_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    replay_audit_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    reconciliation_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    finding_count: int = Field(ge=0)
    finding_counts: dict[str, int]
    replay_event_count: int = Field(ge=0)
    network_calls: Literal[0] = 0
    oms_submit_attempted: Literal[False] = False
    broker_identifiers_present: Literal[False] = False
    external_network_calls: dict[str, int] = Field(
        default_factory=lambda: {
            "KIS": 0,
            "OMS": 0,
            "OPENROUTER": 0,
            "TELEGRAM": 0,
        }
    )
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Reconciliation manifest time must be timezone-aware")
        return value

    @field_validator("external_network_calls")
    @classmethod
    def validate_external_network_calls(cls, value: dict[str, int]) -> dict[str, int]:
        required = {"KIS", "OMS", "OPENROUTER", "TELEGRAM"}
        normalized = {str(key).upper(): int(count) for key, count in value.items()}
        if set(normalized) != required or any(normalized.values()):
            raise ValueError("Reconciliation network calls must all be zero")
        return dict(sorted(normalized.items()))

    @model_validator(mode="after")
    def validate_manifest(self) -> "PaperReconciliationManifest":
        if reconciliation_manifest_fingerprint(self) != self.output_fingerprint:
            raise ValueError("Reconciliation manifest fingerprint mismatch")
        if self.manifest_id != "RCM-" + self.output_fingerprint[:24]:
            raise ValueError("Reconciliation manifest ID mismatch")
        return self

    def model_post_init(self, __context) -> None:
        assert_paper_ledger_safe(self.model_dump(mode="json"))


def build_reconciliation_manifest(
    *,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
    result: PaperReconciliationResult,
    created_at: datetime,
) -> PaperReconciliationManifest:
    if result.ledger_id != ledger.ledger_id or pnl.ledger_id != ledger.ledger_id:
        raise PaperReconciliationManifestError("RECONCILIATION_LEDGER_LINEAGE_MISMATCH")
    if result.invariant_audit.ledger_output_fingerprint != ledger.output_fingerprint:
        raise PaperReconciliationManifestError("RECONCILIATION_LEDGER_FINGERPRINT_MISMATCH")
    if result.invariant_audit.pnl_output_fingerprint != pnl.output_fingerprint:
        raise PaperReconciliationManifestError("RECONCILIATION_PNL_FINGERPRINT_MISMATCH")
    if reconciliation_result_fingerprint(result) != result.output_fingerprint:
        raise PaperReconciliationManifestError("RECONCILIATION_RESULT_FINGERPRINT_MISMATCH")
    finding_counts = Counter(
        finding.code.value for finding in result.invariant_audit.findings
    )
    payload = {
        "ledger_id": ledger.ledger_id,
        "status": result.status,
        "source_ledger_fingerprint": ledger.output_fingerprint,
        "source_pnl_fingerprint": pnl.output_fingerprint,
        "invariant_audit_fingerprint": result.invariant_audit.output_fingerprint,
        "replay_audit_fingerprint": result.replay_audit.output_fingerprint,
        "reconciliation_output_fingerprint": result.output_fingerprint,
        "finding_count": len(result.invariant_audit.findings),
        "finding_counts": dict(sorted(finding_counts.items())),
        "replay_event_count": result.replay_audit.replay_event_count,
        "network_calls": 0,
        "oms_submit_attempted": False,
        "broker_identifiers_present": False,
        "external_network_calls": {
            "KIS": 0,
            "OMS": 0,
            "OPENROUTER": 0,
            "TELEGRAM": 0,
        },
    }
    output_fingerprint = reconciliation_manifest_fingerprint(payload)
    return PaperReconciliationManifest(
        manifest_id="RCM-" + output_fingerprint[:24],
        ledger_id=ledger.ledger_id,
        created_at=created_at,
        status=result.status,
        source_ledger_fingerprint=ledger.output_fingerprint,
        source_pnl_fingerprint=pnl.output_fingerprint,
        invariant_audit_fingerprint=result.invariant_audit.output_fingerprint,
        replay_audit_fingerprint=result.replay_audit.output_fingerprint,
        reconciliation_output_fingerprint=result.output_fingerprint,
        finding_count=len(result.invariant_audit.findings),
        finding_counts=dict(sorted(finding_counts.items())),
        replay_event_count=result.replay_audit.replay_event_count,
        output_fingerprint=output_fingerprint,
    )


def write_reconciliation_manifest(
    manifest: PaperReconciliationManifest,
    output_path: str | Path,
) -> Path:
    payload = manifest.model_dump(mode="json")
    assert_paper_ledger_safe(payload)
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
    return path


def reconciliation_manifest_fingerprint(
    value: PaperReconciliationManifest | dict,
) -> str:
    payload = (
        value.model_dump(mode="json")
        if isinstance(value, PaperReconciliationManifest)
        else dict(value)
    )
    for key in ("manifest_id", "output_fingerprint", "created_at"):
        payload.pop(key, None)
    payload.setdefault("schema_version", PAPER_RECONCILIATION_SCHEMA_VERSION)
    return paper_fingerprint(payload)
