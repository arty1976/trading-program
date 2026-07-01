"""Append-only, idempotent, secret-safe P7F execution-plan manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_batch_execution_contracts import (
    assert_execution_plan_safe,
    export_execution_plan_json,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)


class VirtualOrderBatchExecutionManifestError(RuntimeError):
    """Raised when a P7F execution plan cannot be written safely."""


def build_execution_plan_manifest_entry(
    plan: KisVirtualBatchExecutionPlan,
) -> dict[str, Any]:
    try:
        return export_execution_plan_json(plan)
    except Exception as exc:
        raise VirtualOrderBatchExecutionManifestError("EXECUTION_PLAN_MANIFEST_UNSAFE") from exc


def write_execution_plan_manifest(
    path: str | Path,
    plan: KisVirtualBatchExecutionPlan,
) -> Path:
    """Append once by execution_plan_id; identical reruns do not duplicate."""
    try:
        assert_execution_plan_safe(plan)
    except Exception as exc:
        raise VirtualOrderBatchExecutionManifestError("EXECUTION_PLAN_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_execution_plan_manifest_entry(plan)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualOrderBatchExecutionManifestError(
                    "EXECUTION_PLAN_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_batch_execution_plan", {})
            if record.get("execution_plan_id") != plan.execution_plan_id:
                continue
            if record.get("output_fingerprint") != plan.output_fingerprint:
                raise VirtualOrderBatchExecutionManifestError(
                    "EXECUTION_PLAN_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
