"""Append-only P9Y closeout manifest."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_closeout_contracts import (
    assert_dual_write_capture_closeout_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DualWriteCaptureCloseoutEvidence,
)


class DualWriteCaptureCloseoutManifestError(RuntimeError):
    """Raised when the P9Y manifest is unsafe, corrupt, or conflicting."""


def read_dual_write_capture_closeout_manifest(
    path: str | Path,
) -> list[DualWriteCaptureCloseoutEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    records: list[DualWriteCaptureCloseoutEvidence] = []
    seen: dict[str, str] = {}
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["dual_write_capture_closeout"]
            evidence = DualWriteCaptureCloseoutEvidence.model_validate(record)
        except Exception as exc:
            raise DualWriteCaptureCloseoutManifestError("P9Y_MANIFEST_CORRUPT") from exc
        try:
            assert_dual_write_capture_closeout_safe(evidence)
        except Exception as exc:
            raise DualWriteCaptureCloseoutManifestError("P9Y_MANIFEST_UNSAFE") from exc
        previous = seen.setdefault(evidence.closeout_id, evidence.output_fingerprint)
        if previous != evidence.output_fingerprint:
            raise DualWriteCaptureCloseoutManifestError(
                "P9Y_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        records.append(evidence)
    return records


def write_dual_write_capture_closeout_manifest(
    path: str | Path,
    evidence: DualWriteCaptureCloseoutEvidence,
) -> Path:
    try:
        assert_dual_write_capture_closeout_safe(evidence)
    except Exception as exc:
        raise DualWriteCaptureCloseoutManifestError("P9Y_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    for existing in read_dual_write_capture_closeout_manifest(target):
        if existing.closeout_id != evidence.closeout_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise DualWriteCaptureCloseoutManifestError(
                "P9Y_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        return target

    from backend.portfolio.factor_candidate_dual_write_capture_closeout_export import (
        export_dual_write_capture_closeout_json,
    )

    entry = export_dual_write_capture_closeout_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
        handle.flush()
        try:
            import os

            os.fsync(handle.fileno())
        except OSError:
            pass
    return target
