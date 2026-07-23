"""Secret-safe exports for P9X dual-write capture verification."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from backend.portfolio.factor_candidate_dual_write_capture_verification_contracts import (
    assert_dual_write_capture_verification_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationEvidence,
)


def export_dual_write_capture_verification_json(
    evidence: DualWriteCaptureVerificationEvidence,
) -> dict[str, Any]:
    assert_dual_write_capture_verification_safe(evidence)
    return {
        "dual_write_capture_verification": evidence.model_dump(mode="json"),
        "safety": {
            "schema": evidence.schema_version,
            "read_only_verification": True,
            "network_calls": 0,
            "capture_p5c_dualwrite_called": False,
            "p9w_apply_called": False,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
        },
    }


def render_dual_write_capture_verification_markdown(
    evidence: DualWriteCaptureVerificationEvidence,
) -> str:
    assert_dual_write_capture_verification_safe(evidence)
    lines = [
        "# P9X Authorized Dual-Write Capture Verification",
        "",
        f"- verification_id: `{evidence.verification_id}`",
        f"- status: `{evidence.status.value}`",
        f"- p9w_apply_id: `{evidence.p9w_apply_id}`",
        f"- authorization_id: `{evidence.authorization_id}`",
        f"- p8w_capture_id: `{evidence.p8w_capture_id or 'n/a'}`",
        f"- comparison_report_id: `{evidence.comparison_report_id or 'n/a'}`",
        "- network_calls: `0`",
        "- capture/apply/ranking/order/KIS mutation: `blocked`",
        "",
        "## Invariants",
    ]
    lines.extend(f"- `{code}`" for code in evidence.invariant_codes)
    lines.extend(["", "## Reason Codes"])
    lines.extend(f"- `{code}`" for code in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing Inputs"])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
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
