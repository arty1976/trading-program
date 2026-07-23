"""Secret-safe exports for P9W authorized dual-write capture apply."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from backend.portfolio.factor_candidate_dual_write_capture_apply_contracts import (
    assert_dual_write_capture_apply_event_safe,
    assert_dual_write_capture_apply_safe,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_manifest import (
    DualWriteCaptureApplyJournalState,
)
from backend.portfolio.factor_candidate_dual_write_capture_apply_models import (
    DualWriteCaptureApplyEvidence,
    DualWriteCaptureApplyJournalEvent,
)


def export_dual_write_capture_apply_event_json(
    event: DualWriteCaptureApplyJournalEvent,
) -> dict[str, Any]:
    assert_dual_write_capture_apply_event_safe(event)
    return {
        "dual_write_capture_apply_event": event.model_dump(mode="json"),
        "safety": {
            "schema": event.schema_version,
            "append_only": True,
            "network_calls": 0,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
        },
    }


def export_dual_write_capture_apply_json(
    evidence: DualWriteCaptureApplyEvidence,
) -> dict[str, Any]:
    assert_dual_write_capture_apply_safe(evidence)
    return {
        "dual_write_capture_apply": evidence.model_dump(mode="json"),
        "safety": {
            "schema": evidence.schema_version,
            "authorization_consumed": evidence.authorization_id,
            "network_calls": 0,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
        },
    }


def export_dual_write_capture_apply_state_json(
    state: DualWriteCaptureApplyJournalState,
) -> dict[str, Any]:
    return {
        "dual_write_capture_apply_journal_state": state.model_dump(mode="json"),
        "safety": {
            "append_only": True,
            "network_calls": 0,
            "ranking_replacement_allowed": False,
            "target_order_path_allowed": False,
            "kis_path_allowed": False,
        },
    }


def export_dual_write_capture_apply_markdown(
    evidence: DualWriteCaptureApplyEvidence,
) -> str:
    assert_dual_write_capture_apply_safe(evidence)
    lines = [
        "# P9W Authorized Dual-Write Capture Apply",
        "",
        f"- apply_id: `{evidence.apply_id}`",
        f"- status: `{evidence.status.value}`",
        f"- authorization_id: `{evidence.authorization_id}`",
        f"- readiness_id: `{evidence.readiness_id}`",
        f"- p8w_capture_id: `{evidence.p8w_capture_id or 'n/a'}`",
        f"- comparison_report_id: `{evidence.comparison_report_id or 'n/a'}`",
        "- network_calls: `0`",
        "- ranking/order/KIS paths: `blocked`",
        "",
        "## Reason Codes",
    ]
    lines.extend(f"- `{code}`" for code in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing Inputs"])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    return "\n".join(lines) + "\n"


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value
