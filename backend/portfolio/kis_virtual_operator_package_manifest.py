"""Append-only, idempotent P7K operator package manifest."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_safe,
    export_operator_package_json,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    KisVirtualOperatorPackage,
)


class VirtualOperatorPackageManifestError(RuntimeError):
    """Raised when a P7K manifest is unsafe, corrupt, or conflicting."""


def build_operator_package_manifest_entry(
    package: KisVirtualOperatorPackage,
) -> dict[str, Any]:
    try:
        return export_operator_package_json(package)
    except Exception as exc:
        raise VirtualOperatorPackageManifestError("P7K_MANIFEST_UNSAFE") from exc


def write_operator_package_manifest(
    path: str | Path,
    package: KisVirtualOperatorPackage,
) -> Path:
    try:
        assert_operator_package_safe(package)
    except Exception as exc:
        raise VirtualOperatorPackageManifestError("P7K_MANIFEST_UNSAFE") from exc
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    entry = build_operator_package_manifest_entry(package)
    if target.exists():
        for line in target.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                existing = json.loads(line)
            except json.JSONDecodeError as exc:
                raise VirtualOperatorPackageManifestError(
                    "P7K_MANIFEST_CORRUPT"
                ) from exc
            record = existing.get("kis_virtual_operator_package", {})
            if record.get("package_id") != package.package_id:
                continue
            if record.get("output_fingerprint") != package.output_fingerprint:
                raise VirtualOperatorPackageManifestError(
                    "P7K_MANIFEST_IDEMPOTENCY_CONFLICT"
                )
            return target
    line = json.dumps(entry, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(line + "\n")
    return target
