"""Append-only, idempotent P8G exit evaluation manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_exit_policy_contracts import (
    assert_exit_evaluation_safe,
    export_exit_evaluation_json,
)
from backend.portfolio.kis_virtual_exit_policy_models import (
    KisVirtualExitEvaluationEvidence,
)


class VirtualExitPolicyManifestError(RuntimeError):
    """Raised when a P8G manifest is unsafe, corrupt, or conflicting."""


def build_exit_policy_manifest_entry(
    evidence: KisVirtualExitEvaluationEvidence,
) -> dict[str, Any]:
    try:
        return export_exit_evaluation_json(evidence)
    except Exception as exc:
        raise VirtualExitPolicyManifestError("P8G_MANIFEST_UNSAFE") from exc


def write_exit_policy_manifest(
    path: str | Path,
    evidence: KisVirtualExitEvaluationEvidence,
) -> Path:
    try:
        assert_exit_evaluation_safe(evidence)
    except Exception as exc:
        raise VirtualExitPolicyManifestError("P8G_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_exit_policy_manifest_entry(evidence)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualExitPolicyManifestError("P8G_MANIFEST_CORRUPT") from exc
            record = existing.get("kis_virtual_exit_evaluation", {})
            if record.get("exit_evaluation_id") != evidence.exit_evaluation_id:
                continue
            if record.get("output_fingerprint") != evidence.output_fingerprint:
                raise VirtualExitPolicyManifestError(
                    "P8G_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
