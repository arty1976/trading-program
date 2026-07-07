"""P8W secret-safe capture evidence exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.factor_candidate_dualwrite_capture_contracts import (
    assert_dualwrite_capture_payload_safe,
    assert_dualwrite_capture_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CandidateDualwriteCaptureEvidence,
)


def export_dualwrite_capture_json(
    evidence: CandidateDualwriteCaptureEvidence,
) -> dict[str, Any]:
    assert_dualwrite_capture_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "p5c_dualwrite_capture": evidence.model_dump(mode="json"),
        "legacy_selection_authoritative": True,
        "candidate_selection_replacement_blocked": True,
        "ranking_application_blocked": True,
        "rollback_execution_blocked": True,
    }
    assert_dualwrite_capture_payload_safe(payload)
    return payload


def render_dualwrite_capture_markdown(
    evidence: CandidateDualwriteCaptureEvidence,
) -> str:
    export_dualwrite_capture_json(evidence)
    lines = [
        "# P8W P5C Dual-Write Capture",
        "",
        f"- Capture: `{evidence.capture_id}`",
        f"- As of: `{evidence.as_of_date.isoformat()}`",
        f"- Activation transition: `{evidence.activation_transition_id}`",
        f"- Source promotion gate: `{evidence.source_gate_id or 'NONE'}`",
        f"- Adoption: `{evidence.adoption_id}`",
        f"- Policy fingerprint: `{evidence.policy_fingerprint}`",
        f"- Legacy capture source: **{evidence.legacy_capture_source.value}**",
        f"- Cross-section rows: `{evidence.row_count}`",
        f"- Legacy record: `{evidence.legacy_record_id}`",
        f"- Adopted record: `{evidence.adopted_record_id}`",
        f"- Comparison report: `{evidence.comparison_report_id or 'NONE'}`",
        f"- Comparison status: "
        f"**{evidence.comparison_status.value if evidence.comparison_status else 'SKIPPED'}**",
        "",
        "- Legacy selection unchanged: true",
        "- Candidate selection replacement allowed: false",
        "- Adopted ranking authoritative: false",
        "- Target weight / order intent / paper order / OMS draft allowed: false",
        "- KIS path allowed: false",
        "- Rollback execution allowed: false",
        f"- Network calls: `{evidence.network_calls}`",
        "",
        "## Reason codes",
        "",
    ]
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    if evidence.missing_inputs:
        lines.extend(["", "## Missing inputs", ""])
        lines.extend(f"- `{item}`" for item in evidence.missing_inputs)
    lines.extend(
        [
            "",
            "This capture only mirrors the P5C legacy ranking and the adopted "
            "shadow ranking into the P8V dual-write store. The production P5C "
            "candidate selection result remains the legacy output; nothing here "
            "replaces it, and no target/order/OMS/KIS path is reachable.",
            "",
        ]
    )
    return "\n".join(lines)
