"""Append-only P5I candidate order preflight manifest writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.execution.candidate_order.models import (
    CandidateOrderPreflightSnapshot,
    _assert_preflight_safe,
)


def write_candidate_order_preflight_manifest(
    snapshot: CandidateOrderPreflightSnapshot,
    *,
    artifact_root: str | Path = "artifacts/candidate_order_preflight",
) -> Path:
    """Write a redacted preflight manifest atomically.

    CRITICAL: This manifest never contains computed order quantity or price.
    """
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Candidate order preflight manifest already exists")

    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "evidence": [item.model_dump(mode="json") for item in snapshot.evidence],
        "warnings": snapshot.warnings,
        "errors": snapshot.errors,
    }
    _assert_preflight_safe(payload)

    temporary = root / f".{snapshot.snapshot_id}.{uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
