"""Operator-safe P8D JSON and Markdown exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_contracts import (
    assert_risk_policy_persistable,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION,
    StoredRiskPolicy,
    risk_policy_storage_payload,
)
from backend.portfolio.kis_virtual_risk_policy_review import summarize_risk_policy


def export_risk_policy_review_json(stored: StoredRiskPolicy) -> dict[str, Any]:
    assert_risk_policy_persistable(stored.evidence, expected_checks=stored.checks)
    payload = {
        "schema_version": KIS_VIRTUAL_RISK_POLICY_PERSISTENCE_SCHEMA_VERSION,
        "summary": summarize_risk_policy(stored),
        "risk_policy_evidence": risk_policy_storage_payload(stored.evidence),
        "checks": [item.model_dump(mode="json") for item in stored.checks],
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "revocations": [item.model_dump(mode="json") for item in stored.revocations],
        "superseded_by": (
            stored.superseded_by.model_dump(mode="json")
            if stored.superseded_by
            else None
        ),
        "supersedes": [item.model_dump(mode="json") for item in stored.supersedes],
        "persisted_at": stored.persisted_at.isoformat(),
        "policy_only": True,
        "order_submission_allowed": False,
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_risk_policy_review_markdown(stored: StoredRiskPolicy) -> str:
    export_risk_policy_review_json(stored)
    summary = summarize_risk_policy(stored)
    policy = stored.evidence.policy
    lines = [
        "# KIS Virtual Versioned Risk Policy Persistence Review",
        "",
        f"- Policy: `{stored.evidence.risk_policy_id}`",
        f"- Policy version: `{policy.policy_version or 'MISSING'}`",
        f"- P8C source status: **{stored.evidence.status.value}**",
        f"- P8D lifecycle status: **{stored.policy_status.value}**",
        f"- Source design: `{stored.evidence.design_id}` / {stored.evidence.design_status.value}",
        f"- Effective from: `{policy.effective_from or 'MISSING'}`",
        f"- Effective until: `{policy.effective_until or 'OPEN'}`",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        f"- Revoked / superseded: {str(summary['revoked']).lower()} / {str(summary['superseded']).lower()}",
        "- Policy only: true",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Pre-trade checks",
        "",
    ]
    lines.extend(
        f"- {item.check_name}: required={str(item.required).lower()}, enabled={str(item.enabled).lower()}"
        for item in stored.checks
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
export_risk_policy_persistence_json = export_risk_policy_review_json
render_risk_policy_persistence_markdown = render_risk_policy_review_markdown
