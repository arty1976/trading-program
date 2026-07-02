"""Append-only, idempotent JSONL manifest for P8K factor comparison evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.backtest.factor_comparison_models import (
    FactorScoringComparisonEvidence,
    assert_factor_comparison_safe,
)
from backend.backtest.factor_comparison_report import export_factor_comparison_json


class FactorComparisonManifestError(RuntimeError):
    """Raised when a P8K manifest is unsafe, corrupt, or conflicting."""


def write_factor_comparison_manifest(
    path: str | Path, evidence: FactorScoringComparisonEvidence
) -> Path:
    try:
        assert_factor_comparison_safe(evidence)
    except Exception as exc:
        raise FactorComparisonManifestError("P8K_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FactorComparisonManifestError("P8K_MANIFEST_CORRUPT") from exc
            record = document.get("factor_comparison_evidence", {})
            if record.get("comparison_id") != evidence.comparison_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise FactorComparisonManifestError("P8K_MANIFEST_IDEMPOTENCY_CONFLICT")
            return target
    serialized = json.dumps(
        export_factor_comparison_json(evidence),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
    return target
