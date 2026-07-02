"""Operator-safe P8B JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_live_gate_design_persistence_contracts import (
    assert_live_gate_design_persistable,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION,
    StoredLiveGateDesign,
    live_gate_design_storage_payload,
)
from backend.portfolio.kis_virtual_live_gate_design_review import (
    summarize_live_gate_design,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)


def export_live_gate_design_review_json(
    stored: StoredLiveGateDesign,
) -> dict[str, Any]:
    assert_live_gate_design_persistable(
        stored.evidence,
        expected_contract_fingerprints=stored.contract_fingerprints,
    )
    payload = {
        "schema_version": KIS_VIRTUAL_LIVE_GATE_DESIGN_PERSISTENCE_SCHEMA_VERSION,
        "summary": summarize_live_gate_design(stored),
        "live_gate_design_evidence": live_gate_design_storage_payload(
            stored.evidence
        ),
        "contract_fingerprints": stored.contract_fingerprints,
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "revocations": [
            item.model_dump(mode="json") for item in stored.revocations
        ],
        "superseded_by": (
            stored.superseded_by.model_dump(mode="json")
            if stored.superseded_by
            else None
        ),
        "supersedes": [
            item.model_dump(mode="json") for item in stored.supersedes
        ],
        "persisted_at": stored.persisted_at.isoformat(),
        "design_only": True,
        "order_submission_allowed": False,
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_live_gate_design_review_markdown(stored: StoredLiveGateDesign) -> str:
    export_live_gate_design_review_json(stored)
    summary = summarize_live_gate_design(stored)
    lines = [
        "# KIS Virtual Live-Gate Design Persistence Review",
        "",
        f"- Design: `{stored.evidence.design_id}`",
        f"- P8A source status: **{stored.evidence.status.value}**",
        f"- P8B lifecycle status: **{stored.design_status.value}**",
        f"- Operator package: `{stored.evidence.operator_package_id}`",
        f"- Readiness: `{stored.evidence.readiness_id}`",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        f"- Revoked / superseded: {str(summary['revoked']).lower()} / {str(summary['superseded']).lower()}",
        "- Design only: true",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Contract fingerprints",
        "",
    ]
    lines.extend(
        f"- {name}: `{fingerprint}`"
        for name, fingerprint in sorted(stored.contract_fingerprints.items())
    )
    lines.extend(["", "## Reviews", ""])
    lines.extend(
        [
            f"- {item.decision.value} by {item.operator_name}: {item.reason}"
            for item in stored.reviews
        ]
        or ["- No operator review recorded."]
    )
    lines.append("")
    return "\n".join(lines)


# Short aliases match the source-stage naming style.
export_live_gate_design_json = export_live_gate_design_review_json
render_live_gate_design_markdown = render_live_gate_design_review_markdown
