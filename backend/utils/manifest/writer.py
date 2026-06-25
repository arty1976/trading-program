"""P5J manifest writer: file and DB persistence."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from backend.utils.manifest.models import DryRunManifest, assert_manifest_secret_safe

KST = ZoneInfo("Asia/Seoul")


def write_dry_run_manifest(
    manifest: DryRunManifest,
    *,
    artifact_root: str | Path = "artifacts/dry_run_manifests",
) -> Path:
    """Write manifest to an append-only JSON file atomically."""
    root = Path(artifact_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{manifest.run_id}.json"
    if destination.exists():
        raise FileExistsError("Dry run manifest already exists")
    payload = manifest.model_dump(mode="json")
    assert_manifest_secret_safe(payload)
    temporary = root / f".{manifest.run_id}.{uuid4().hex}.tmp"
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


async def store_manifest_in_db(manifest: DryRunManifest) -> bool:
    """Store manifest summary in SystemHealth table.

    Returns True on success, False on failure (non-fatal).
    """
    try:
        from backend.db.models.system import SystemHealth
        from backend.db.session import get_session

        now = datetime.now(KST)
        payload = manifest.model_dump(mode="json")
        assert_manifest_secret_safe(payload)

        details: dict[str, Any] = {
            "manifest_type": "p5j_dry_run",
            "run_id": manifest.run_id,
            "schema_version": manifest.schema_version,
            "trade_date": manifest.trade_date,
            "trading_mode": manifest.trading_mode,
            "status": manifest.status.value,
            "oms_submit_attempted": manifest.oms_submit_attempted,
            "total_network_calls": manifest.total_network_calls,
            "secret_safe": manifest.secret_safe,
            "abort_point": manifest.abort_point,
            "abort_reason": manifest.abort_reason,
            "step_count": len(manifest.steps),
            "steps": [
                {
                    "step_id": s.step_id,
                    "step_name": s.step_name,
                    "status": s.status.value,
                    "network_calls": s.network_calls,
                    "is_abort_point": s.is_abort_point,
                    "lineage_chain_hash": s.lineage_chain_hash,
                }
                for s in manifest.steps
            ],
            "config_verification": {
                "trading_mode": manifest.config_verification.trading_mode,
                "kis_env": manifest.config_verification.kis_env,
                "live_auto_enabled": manifest.config_verification.live_auto_enabled,
                "kis_real_order_enabled": manifest.config_verification.kis_real_order_enabled,
            },
        }

        record = SystemHealth(
            timestamp=now,
            process_status=manifest.status.value,
            db_status="OK",
            api_status="OFFLINE",
            details=details,
        )
        async with get_session() as session:
            session.add(record)
        return True
    except Exception:
        return False
