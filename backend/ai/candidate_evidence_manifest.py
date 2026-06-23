"""Append-only JSON artifact writer for P5D Qwen evidence packets."""

from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

from backend.ai.candidate_evidence_models import (
    CandidateEvidencePacket,
    assert_safe_evidence,
)


def write_candidate_evidence_manifest(
    packet: CandidateEvidencePacket,
    *,
    artifact_root: str | Path = "artifacts/candidate_evidence",
) -> Path:
    root = Path(artifact_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{packet.packet_id}.json"
    if destination.exists():
        raise FileExistsError("Candidate evidence manifest already exists")
    payload = {
        "manifest": packet.manifest.model_dump(mode="json"),
        "market_regime": packet.market_regime.model_dump(mode="json"),
        "items": [item.model_dump(mode="json") for item in packet.items],
        "qwen_inputs": [item.model_dump(mode="json") for item in packet.qwen_inputs],
        "warnings": packet.warnings,
        "errors": packet.errors,
    }
    assert_safe_evidence(payload)
    temporary = root / f".{packet.packet_id}.{uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
