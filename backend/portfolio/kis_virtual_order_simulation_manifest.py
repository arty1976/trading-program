"""Append-only, idempotent, secret-safe P7B order simulation manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_order_simulation_contracts import (
    assert_simulation_safe,
    export_simulation_json,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)


class VirtualOrderSimulationManifestError(RuntimeError):
    """Raised when a P7B simulation result cannot be written safely."""


def build_simulation_manifest_entry(
    result: KisVirtualOrderSimulationResult,
) -> dict[str, Any]:
    try:
        return export_simulation_json(result)
    except Exception as exc:
        raise VirtualOrderSimulationManifestError("SIMULATION_MANIFEST_UNSAFE") from exc


def write_simulation_manifest(
    path: str | Path,
    result: KisVirtualOrderSimulationResult,
) -> Path:
    """Append once by simulation_id; identical reruns do not duplicate evidence."""
    try:
        assert_simulation_safe(result)
    except Exception as exc:
        raise VirtualOrderSimulationManifestError("SIMULATION_MANIFEST_UNSAFE") from exc

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_simulation_manifest_entry(result)

    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualOrderSimulationManifestError(
                    "SIMULATION_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_order_simulation", {})
            if record.get("simulation_id") != result.simulation_id:
                continue
            if record.get("output_fingerprint") != result.output_fingerprint:
                raise VirtualOrderSimulationManifestError(
                    "SIMULATION_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target

    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
