"""Append-only, idempotent JSONL manifest for P8J walk-forward evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.backtest.walkforward_models import (
    WalkForwardEvidence,
    assert_walkforward_safe,
)
from backend.backtest.walkforward_report import export_walkforward_json


class WalkForwardManifestError(RuntimeError):
    """Raised when a P8J manifest is unsafe, corrupt, or conflicting."""


def write_walkforward_manifest(path: str | Path, evidence: WalkForwardEvidence) -> Path:
    try:
        assert_walkforward_safe(evidence)
    except Exception as exc:
        raise WalkForwardManifestError("P8J_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as exc:
                raise WalkForwardManifestError("P8J_MANIFEST_CORRUPT") from exc
            record = document.get("walkforward_evidence", {})
            if record.get("walkforward_id") != evidence.walkforward_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise WalkForwardManifestError("P8J_MANIFEST_IDEMPOTENCY_CONFLICT")
            return target
    serialized = json.dumps(
        export_walkforward_json(evidence),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
    return target
