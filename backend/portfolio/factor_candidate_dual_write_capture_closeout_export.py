"""Secret-safe P9Y closeout exports."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from backend.portfolio.factor_candidate_dual_write_capture_closeout_contracts import (
    assert_dual_write_capture_closeout_event_safe,
    assert_dual_write_capture_closeout_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_closeout_models import (
    DualWriteCaptureCloseoutEvidence,
    DualWriteCaptureCloseoutJournalEvent,
)


def export_dual_write_capture_closeout_event_json(
    event: DualWriteCaptureCloseoutJournalEvent,
) -> dict[str, Any]:
    assert_dual_write_capture_closeout_event_safe(event)
    return {
        "dual_write_capture_closeout_event": event.model_dump(mode="json"),
        "safety": {
            "schema": event.schema_version,
            "append_only_closeout": True,
            "network_calls": 0,
            "capture_p5c_dualwrite_called": False,
            "p8w_runner_called": False,
            "p9w_apply_called": False,
            "p9x_export_runner_called": False,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
        },
    }


def export_dual_write_capture_closeout_json(
    evidence: DualWriteCaptureCloseoutEvidence,
) -> dict[str, Any]:
    assert_dual_write_capture_closeout_safe(evidence)
    return {
        "dual_write_capture_closeout": evidence.model_dump(mode="json"),
        "safety": {
            "schema": evidence.schema_version,
            "closeout_only": True,
            "network_calls": 0,
            "capture_p5c_dualwrite_called": False,
            "p8w_runner_called": False,
            "p9w_apply_called": False,
            "p9x_export_runner_called": False,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
            "live_approval_enabled": False,
            "live_auto_enabled": False,
        },
    }


def render_dual_write_capture_closeout_markdown(
    evidence: DualWriteCaptureCloseoutEvidence,
) -> str:
    assert_dual_write_capture_closeout_safe(evidence)
    lines = [
        "# P9Y Authorized Dual-Write Capture Closeout",
        "",
        f"- closeout_id: `{evidence.closeout_id}`",
        f"- status: `{evidence.status.value}`",
        f"- p9x_verification_id: `{evidence.p9x_verification_id}`",
        f"- p9w_apply_id: `{evidence.p9w_apply_id}`",
        f"- p9v_authorization_id: `{evidence.p9v_authorization_id}`",
        f"- p8w_capture_id: `{evidence.p8w_capture_id}`",
        f"- p5c_capture_identity: `{evidence.p5c_capture_identity}`",
        "- network_calls: `0`",
        "- capture/apply/verification/ranking/order/KIS mutation: `blocked`",
        "",
        "## Authorization Reuse Check",
        f"- scope: `{evidence.authorization_reuse_check_scope}`",
    ]
    lines.extend(
        f"- limitation: `{item}`" for item in evidence.authorization_reuse_limitations
    )
    lines.extend(["", "## Invariants"])
    lines.extend(f"- `{code}`" for code in evidence.invariant_codes)
    lines.extend(["", "## Reason Codes"])
    lines.extend(f"- `{code}`" for code in evidence.reason_codes)
    return "\n".join(lines) + "\n"


def atomic_write_json(path: str | Path, payload: dict[str, Any]) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    data = json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    tmp.write_text(data + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return target


def atomic_write_text(path: str | Path, text: str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, target)
    return target
