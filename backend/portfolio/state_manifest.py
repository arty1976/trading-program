"""Append-only P5G portfolio state manifest writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.portfolio.models import (
    PortfolioStateSnapshot,
    assert_portfolio_state_safe,
)


def write_portfolio_state_manifest(
    snapshot: PortfolioStateSnapshot,
    *,
    artifact_root: str | Path = "artifacts/portfolio_state",
) -> Path:
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Portfolio state manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "snapshot": {
            "snapshot_id": snapshot.snapshot_id,
            "schema_version": snapshot.schema_version,
            "as_of_date": snapshot.as_of_date.isoformat(),
            "state_timestamp": snapshot.state_timestamp.isoformat(),
            "status": snapshot.status.value,
            "cash": snapshot.cash.model_dump(mode="json"),
            "positions": [
                item.model_dump(mode="json") for item in snapshot.positions
            ],
            "pending_orders": [
                item.model_dump(mode="json") for item in snapshot.pending_orders
            ],
            "exposures": snapshot.exposures.model_dump(mode="json"),
            "daily_usage": snapshot.daily_usage.model_dump(mode="json"),
            "warnings": snapshot.warnings,
            "errors": snapshot.errors,
        },
    }
    assert_portfolio_state_safe(payload)
    temporary = root / f".{snapshot.snapshot_id}.{uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(
                payload,
                ensure_ascii=True,
                indent=2,
                sort_keys=True,
                default=str,
            ),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
