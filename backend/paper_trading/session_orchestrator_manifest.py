"""P6E session orchestrator manifest — append-only, secret-safe evidence."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.session_orchestrator_contracts import (
    assert_day_session_manifest_pass,
)
from backend.paper_trading.session_orchestrator_models import (
    PAPER_ORCHESTRATOR_SCHEMA_VERSION,
    PaperDaySessionManifest,
)


class PaperOrchestratorManifestError(RuntimeError):
    """Raised when P6E orchestrator manifest cannot be written."""


def build_orchestrator_manifest_entry(
    *,
    manifest: PaperDaySessionManifest,
    now: datetime,
) -> dict[str, Any]:
    """Build a JSON-safe evidence dict for appending to the orchestrator manifest log."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise PaperOrchestratorManifestError(
            "ORCHESTRATOR_MANIFEST_TIME_NOT_TIMEZONE_AWARE"
        )
    try:
        assert_day_session_manifest_pass(manifest)
    except Exception as exc:
        raise PaperOrchestratorManifestError(
            "ORCHESTRATOR_MANIFEST_NOT_PASS"
        ) from exc
    entry = {
        "schema_version": PAPER_ORCHESTRATOR_SCHEMA_VERSION,
        "manifest_id": manifest.manifest_id,
        "paper_session_id": manifest.paper_session_id,
        "session_date": manifest.session_date.isoformat(),
        "strategy_id": manifest.strategy_id,
        "p5j_run_id": manifest.p5j_run_id,
        "status": manifest.status,
        "stages": [s.model_dump(mode="json") for s in manifest.stages],
        "report_id": manifest.report_id,
        "report_fingerprint": manifest.report_fingerprint,
        "persistence_receipt_fingerprint": manifest.persistence_receipt_fingerprint,
        "session_replay_fingerprint": manifest.session_replay_fingerprint,
        "ledger_output_fingerprint": manifest.ledger_output_fingerprint,
        "created_at": manifest.created_at.isoformat(),
        "recorded_at": now.isoformat(),
        "network_calls": 0,
        "oms_submit_attempted": False,
        "contains_broker_identifiers": False,
        "output_fingerprint": manifest.output_fingerprint,
    }
    assert_paper_ledger_safe(entry)
    return entry


def write_orchestrator_manifest(
    path: str | Path,
    manifest: PaperDaySessionManifest,
    *,
    now: datetime,
) -> Path:
    """Append one orchestrator evidence line to the manifest JSONL file."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_orchestrator_manifest_entry(manifest=manifest, now=now)
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
