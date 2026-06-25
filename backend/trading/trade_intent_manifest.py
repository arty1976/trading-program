"""Append-only P5H trade-intent manifest writer."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.trading.trade_intent_models import (
    TradeIntentSnapshot,
    assert_trade_intent_safe,
)


def write_trade_intent_manifest(
    snapshot: TradeIntentSnapshot,
    *,
    artifact_root: str | Path = "artifacts/trade_intents",
) -> Path:
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{snapshot.snapshot_id}.json"
    if destination.exists():
        raise FileExistsError("Trade intent manifest already exists")
    payload = {
        "manifest": snapshot.manifest.model_dump(mode="json"),
        "lineage": snapshot.lineage.model_dump(mode="json"),
        "deltas": [delta.model_dump(mode="json") for delta in snapshot.deltas],
        "warnings": snapshot.warnings,
        "errors": snapshot.errors,
    }
    assert_trade_intent_safe(payload)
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
