"""Append-only, idempotent, secret-safe P6F replay batch manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.paper_trading.replay_batch_contracts import assert_replay_batch_safe
from backend.paper_trading.replay_batch_models import PaperReplayBatch


class PaperReplayBatchManifestError(RuntimeError):
    """Raised when P6F manifest evidence cannot be written safely."""


def build_replay_batch_manifest_entry(batch: PaperReplayBatch) -> dict[str, Any]:
    try:
        assert_replay_batch_safe(batch)
    except Exception as exc:
        raise PaperReplayBatchManifestError("REPLAY_BATCH_MANIFEST_UNSAFE") from exc
    return batch.model_dump(mode="json")


def write_replay_batch_manifest(
    path: str | Path,
    batch: PaperReplayBatch,
) -> Path:
    """Append once by batch_id; identical reruns do not duplicate JSONL evidence."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_replay_batch_manifest_entry(batch)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise PaperReplayBatchManifestError(
                    "REPLAY_BATCH_MANIFEST_CORRUPT"
                ) from exc
            if existing.get("batch_id") != batch.batch_id:
                continue
            if existing.get("output_fingerprint") != batch.output_fingerprint:
                raise PaperReplayBatchManifestError(
                    "REPLAY_BATCH_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
