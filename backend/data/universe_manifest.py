"""Append-only JSON artifact writer for P5B Universe Snapshot evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.data.collector_manifest import assert_secret_free
from backend.data.universe_models import UniverseSnapshot


def write_universe_manifest(
    snapshot: UniverseSnapshot,
    *,
    artifact_root: str | Path = "artifacts/universe_runs",
) -> Path:
    root = Path(artifact_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Universe manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "members": [member.model_dump(mode="json") for member in snapshot.members],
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
