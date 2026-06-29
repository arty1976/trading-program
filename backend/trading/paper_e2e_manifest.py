"""P5J manifest hashing and append-only JSON export."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from backend.trading.paper_e2e_models import (
    PaperE2ELineage,
    PaperE2ELineageLink,
    PaperE2EManifest,
    PaperE2ESafetyEvidence,
    PaperE2EStatus,
    PaperE2EStepEvidence,
)


def canonical_fingerprint(value: Any) -> str:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    payload = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def paper_e2e_output_fingerprint(
    *,
    as_of_date: date,
    status: PaperE2EStatus,
    steps: list[PaperE2EStepEvidence],
    lineage_fingerprint: str,
    safety: PaperE2ESafetyEvidence,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
) -> str:
    return canonical_fingerprint(
        {
            "as_of_date": as_of_date.isoformat(),
            "status": status.value,
            "steps": [step.model_dump(mode="json") for step in steps],
            "lineage_fingerprint": lineage_fingerprint,
            "safety": safety.model_dump(mode="json"),
            "warnings": sorted(warnings or []),
            "errors": sorted(errors or []),
        }
    )


def build_paper_e2e_manifest(
    *,
    run_id: str,
    as_of_date: date,
    created_at: datetime,
    status: PaperE2EStatus,
    steps: list[PaperE2EStepEvidence],
    safety: PaperE2ESafetyEvidence,
    warnings: list[str] | None = None,
    errors: list[str] | None = None,
) -> PaperE2EManifest:
    links = [
        PaperE2ELineageLink(
            stage=step.stage,
            input_fingerprints=step.input_fingerprints,
            output_fingerprint=step.output_fingerprint,
        )
        for step in steps
        if step.executed and step.output_fingerprint is not None
    ]
    lineage = PaperE2ELineage(
        links=links,
        lineage_fingerprint=canonical_fingerprint(
            [link.model_dump(mode="json") for link in links]
        ),
    )
    return PaperE2EManifest(
        run_id=run_id,
        as_of_date=as_of_date,
        created_at=created_at,
        status=status,
        steps=steps,
        lineage=lineage,
        safety=safety,
        output_fingerprint=paper_e2e_output_fingerprint(
            as_of_date=as_of_date,
            status=status,
            steps=steps,
            lineage_fingerprint=lineage.lineage_fingerprint,
            safety=safety,
            warnings=warnings,
            errors=errors,
        ),
        warnings=sorted(warnings or []),
        errors=sorted(errors or []),
    )


def write_paper_e2e_manifest(
    manifest: PaperE2EManifest,
    output_path: str | Path,
) -> Path:
    """Write a secret-safe manifest once; existing evidence is never replaced."""

    from backend.trading.paper_e2e_contracts import assert_paper_e2e_external_safe

    payload = manifest.model_dump(mode="json")
    assert_paper_e2e_external_safe(payload)
    path = Path(output_path).expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, sort_keys=True, indent=2)
        handle.write("\n")
    return path
