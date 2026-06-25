"""Append-only P5I candidate-order preflight manifest writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.trading.candidate_order_preflight_models import (
    CandidateOrderPreflightSnapshot,
    assert_candidate_order_preflight_safe,
)


def write_candidate_order_preflight_manifest(
    snapshot: CandidateOrderPreflightSnapshot,
    *,
    artifact_root: str | Path = "artifacts/candidate_order_preflight",
) -> Path:
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Candidate order preflight manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "lineage": snapshot.lineage.model_dump(mode="json"),
        "evidence": [item.model_dump(mode="json") for item in snapshot.evidence],
        "warnings": snapshot.warnings,
        "errors": snapshot.errors,
    }
    assert_candidate_order_preflight_safe(payload)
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
