"""Append-only P5F AI decision bridge manifest writer."""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.ai.decision_bridge_models import (
    AIDecisionBridgeResult,
    AIDecisionBridgeStatus,
    assert_decision_bridge_safe,
)
from backend.strategy.target_weight_models import PortfolioTargetSnapshot


KST = ZoneInfo("Asia/Seoul")


def write_ai_decision_bridge_manifest(
    *,
    input_packet_id: str,
    snapshot: PortfolioTargetSnapshot,
    results: list[AIDecisionBridgeResult],
    artifact_root: str | Path = "artifacts/decision_bridge",
    now: datetime | None = None,
) -> Path:
    """Write bridge evidence without raw AI responses or executable order fields."""
    created_at = (now or datetime.now(KST)).astimezone(KST)
    root = Path(artifact_root)
    root.mkdir(parents=True, exist_ok=True)
    bridge_run_id = f"ADB-{snapshot.as_of_date:%Y%m%d}-{uuid4().hex}"
    reason_counts = Counter(
        code.value for result in results for code in result.reason_codes
    )
    accepted_count = sum(1 for result in results if result.status is AIDecisionBridgeStatus.PASS)
    rejected_count = len(results) - accepted_count
    status = (
        AIDecisionBridgeStatus.PASS
        if results and rejected_count == 0
        else AIDecisionBridgeStatus.FAIL
    )
    bridge_output_fingerprint = _fingerprint(
        input_packet_id=input_packet_id,
        snapshot=snapshot,
        results=results,
    )
    payload = {
        "bridge_run_id": bridge_run_id,
        "input_packet_id": input_packet_id,
        "target_snapshot_id": snapshot.snapshot_id,
        "strategy_id": snapshot.strategy_id,
        "as_of_date": snapshot.as_of_date.isoformat(),
        "created_at": created_at.isoformat(),
        "status": status.value,
        "decision_count": len(results),
        "accepted_count": accepted_count,
        "rejected_count": rejected_count,
        "reason_counts": dict(sorted(reason_counts.items())),
        "target_output_fingerprint": snapshot.output_fingerprint,
        "bridge_output_fingerprint": bridge_output_fingerprint,
        "network_calls": sum(result.network_calls for result in results),
        "safe_events": [result.safe_event for result in results],
    }
    assert_decision_bridge_safe(payload)
    destination = root / f"{bridge_run_id}.json"
    if destination.exists():
        raise FileExistsError("AI decision bridge manifest already exists")
    temporary = root / f".{bridge_run_id}.{uuid4().hex}.tmp"
    try:
        temporary.write_text(
            json.dumps(
                payload,
                ensure_ascii=True,
                indent=2,
                sort_keys=True,
                default=str,
            ),
            encoding="utf-8",
        )
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def _fingerprint(
    *,
    input_packet_id: str,
    snapshot: PortfolioTargetSnapshot,
    results: list[AIDecisionBridgeResult],
) -> str:
    payload = {
        "input_packet_id": input_packet_id,
        "target_snapshot_id": snapshot.snapshot_id,
        "strategy_id": snapshot.strategy_id,
        "target_output_fingerprint": snapshot.output_fingerprint,
        "results": [
            {
                "status": result.status.value,
                "reason_codes": [code.value for code in result.reason_codes],
                "safe_event": result.safe_event,
            }
            for result in results
        ],
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
