"""Append-only, idempotent JSONL manifest for P8M validation evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_engine_validation_contracts import (
    assert_validation_evidence_safe,
    export_factor_validation_json,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationEvidence,
)


class FactorEngineValidationManifestError(RuntimeError):
    """Raised when a P8M manifest is unsafe, corrupt, or conflicting."""


def write_factor_validation_manifest(
    path: str | Path, evidence: FactorEngineValidationEvidence
) -> Path:
    try:
        assert_validation_evidence_safe(evidence)
    except Exception as exc:
        raise FactorEngineValidationManifestError("P8M_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except json.JSONDecodeError as exc:
                raise FactorEngineValidationManifestError(
                    "P8M_MANIFEST_CORRUPT"
                ) from exc
            record = document.get("factor_engine_validation", {})
            if record.get("validation_id") != evidence.validation_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise FactorEngineValidationManifestError(
                    "P8M_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    serialized = json.dumps(
        export_factor_validation_json(evidence),
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(serialized + "\n")
    return target
