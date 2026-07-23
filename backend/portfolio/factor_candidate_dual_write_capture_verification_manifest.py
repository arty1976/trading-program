"""Append-only P9X verification manifest."""

from __future__ import annotations

import json
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_verification_contracts import (
    assert_dual_write_capture_verification_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationEvidence,
)


class DualWriteCaptureVerificationManifestError(RuntimeError):
    """Raised when the P9X manifest is unsafe, corrupt, or conflicting."""


def read_dual_write_capture_verification_manifest(
    path: str | Path,
) -> list[DualWriteCaptureVerificationEvidence]:
    target = Path(path)
    if not target.exists():
        return []
    records: list[DualWriteCaptureVerificationEvidence] = []
    seen: dict[str, str] = {}
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            document = json.loads(line)
            record = document["dual_write_capture_verification"]
            evidence = DualWriteCaptureVerificationEvidence.model_validate(record)
        except Exception as exc:
            raise DualWriteCaptureVerificationManifestError(
                "P9X_MANIFEST_CORRUPT"
            ) from exc
        try:
            assert_dual_write_capture_verification_safe(evidence)
        except Exception as exc:
            raise DualWriteCaptureVerificationManifestError(
                "P9X_MANIFEST_UNSAFE"
            ) from exc
        previous = seen.setdefault(evidence.verification_id, evidence.output_fingerprint)
        if previous != evidence.output_fingerprint:
            raise DualWriteCaptureVerificationManifestError(
                "P9X_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        records.append(evidence)
    return records


def write_dual_write_capture_verification_manifest(
    path: str | Path,
    evidence: DualWriteCaptureVerificationEvidence,
) -> Path:
    try:
        assert_dual_write_capture_verification_safe(evidence)
    except Exception as exc:
        raise DualWriteCaptureVerificationManifestError("P9X_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    for existing in read_dual_write_capture_verification_manifest(target):
        if existing.verification_id != evidence.verification_id:
            continue
        if existing.output_fingerprint != evidence.output_fingerprint:
            raise DualWriteCaptureVerificationManifestError(
                "P9X_MANIFEST_IDEMPOTENCY_CONFLICT"
            )
        return target

    from backend.portfolio.factor_candidate_dual_write_capture_verification_export import (
        export_dual_write_capture_verification_json,
    )

    entry = export_dual_write_capture_verification_json(evidence)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(
            json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
            + "\n"
        )
    return target
