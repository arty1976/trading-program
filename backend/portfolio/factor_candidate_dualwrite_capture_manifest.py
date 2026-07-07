"""Append-only idempotent JSONL manifest for P8W capture evidence."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_dualwrite_capture_contracts import (
    assert_dualwrite_capture_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
)


class CandidateDualwriteCaptureManifestError(RuntimeError):
    """Raised when a P8W capture manifest is unsafe, corrupt, or conflicting."""


def write_dualwrite_capture_manifest(
    path: str | Path,
    evidence: CandidateDualwriteCaptureEvidence,
) -> Path:
    try:
        assert_dualwrite_capture_safe(evidence)
        from backend.portfolio.factor_candidate_dualwrite_capture_export import (
            export_dualwrite_capture_json,
        )

        entry = export_dualwrite_capture_json(evidence)
    except Exception as exc:
        raise CandidateDualwriteCaptureManifestError("P8W_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                document = json.loads(line)
            except (json.JSONDecodeError, TypeError) as exc:
                raise CandidateDualwriteCaptureManifestError(
                    "P8W_MANIFEST_CORRUPT"
                ) from exc
            record = document.get("p5c_dualwrite_capture")
            if not isinstance(record, dict):
                raise CandidateDualwriteCaptureManifestError("P8W_MANIFEST_CORRUPT")
            if record.get("capture_id") != evidence.capture_id:
                if record.get("as_of_date") == evidence.as_of_date.isoformat():
                    raise CandidateDualwriteCaptureManifestError(
                        "P8W_MANIFEST_DUPLICATE_DAY"
                    )
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise CandidateDualwriteCaptureManifestError(
                    "P8W_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
