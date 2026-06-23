"""Append-only P5E portfolio target manifest writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.strategy.target_weight_models import (
    PortfolioTargetSnapshot,
    assert_target_weight_safe,
)


def write_portfolio_target_manifest(
    snapshot: PortfolioTargetSnapshot,
    *,
    artifact_root: str | Path = "artifacts/portfolio_targets",
) -> Path:
    """Write a new target-weight evidence manifest atomically."""
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Portfolio target manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "lineage": snapshot.lineage.model_dump(mode="json"),
        "constraints": snapshot.constraints.model_dump(mode="json"),
        "proposals": [
            proposal.model_dump(mode="json") for proposal in snapshot.proposals
        ],
        "decision_evidence": [
            evidence.model_dump(mode="json") for evidence in snapshot.decision_evidence
        ],
        "warnings": snapshot.warnings,
        "errors": snapshot.errors,
    }
    assert_target_weight_safe(payload)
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
