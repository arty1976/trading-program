"""Append-only JSON artifact writer for P5C factor snapshot evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.data.collector_manifest import assert_secret_free
from backend.data.factor_models import FactorSnapshot


def write_factor_manifest(
    snapshot: FactorSnapshot,
    *,
    artifact_root: str | Path = "artifacts/factor_runs",
) -> Path:
    root = Path(artifact_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Factor manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "market_regime": snapshot.market_regime.model_dump(mode="json"),
        "scores": [score.model_dump(mode="json") for score in snapshot.scores],
        "candidates": [
            candidate.model_dump(mode="json") for candidate in snapshot.candidates
        ],
        "warnings": snapshot.warnings,
        "errors": snapshot.errors,
    }
    assert_secret_free(payload)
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
