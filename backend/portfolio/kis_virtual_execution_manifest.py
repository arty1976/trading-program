"""Append-only, idempotent, secret-safe P6K execution evidence manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_execution_export import (
    assert_execution_safe,
    export_execution_json,
)
from backend.portfolio.kis_virtual_execution_models import (
    ExecutionStatus,
    KisVirtualExecutionResult,
)


class KisVirtualExecutionManifestError(RuntimeError):
    """Raised when P6K execution evidence cannot be written safely."""


def build_execution_manifest_entry(
    result: KisVirtualExecutionResult,
) -> dict[str, Any]:
    try:
        return export_execution_json(result)
    except Exception as exc:
        raise KisVirtualExecutionManifestError("EXECUTION_MANIFEST_UNSAFE") from exc


def has_successful_execution(path: str | Path, smoke_result_id: str) -> bool:
    """True if a PASS execution for ``smoke_result_id`` is already recorded."""
    target = Path(path)
    if not target.exists():
        return False
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            existing = json.loads(line)
        except json.JSONDecodeError as exc:
            raise KisVirtualExecutionManifestError("EXECUTION_MANIFEST_CORRUPT") from exc
        record = existing.get("kis_virtual_execution", {})
        if (
            record.get("smoke_result_id") == smoke_result_id
            and record.get("status") == ExecutionStatus.PASS.value
        ):
            return True
    return False


def write_execution_manifest(
    path: str | Path,
    result: KisVirtualExecutionResult,
) -> Path:
    """Append once by execution_id; identical reruns do not duplicate evidence."""
    try:
        assert_execution_safe(result)
    except Exception as exc:
        raise KisVirtualExecutionManifestError("EXECUTION_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_execution_manifest_entry(result)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise KisVirtualExecutionManifestError(
                    "EXECUTION_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_execution", {})
            if record.get("execution_id") != result.execution_id:
                continue
            if record.get("output_fingerprint") != result.output_fingerprint:
                raise KisVirtualExecutionManifestError(
                    "EXECUTION_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
