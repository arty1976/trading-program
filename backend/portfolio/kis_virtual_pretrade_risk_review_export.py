"""Operator-safe P8F JSON and Markdown persistence-review exports."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_contracts import (
    assert_pretrade_risk_persistable,
)
from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    KIS_VIRTUAL_PRETRADE_RISK_PERSISTENCE_SCHEMA_VERSION,
    StoredPretradeRiskEvaluation,
    pretrade_risk_storage_payload,
)
from backend.portfolio.kis_virtual_pretrade_risk_review import (
    summarize_pretrade_risk_evaluation,
)


def export_pretrade_risk_review_json(
    stored: StoredPretradeRiskEvaluation,
) -> dict[str, Any]:
    assert_pretrade_risk_persistable(stored.evidence)
    payload = {
        "schema_version": KIS_VIRTUAL_PRETRADE_RISK_PERSISTENCE_SCHEMA_VERSION,
        "summary": summarize_pretrade_risk_evaluation(stored),
        "pretrade_risk_evidence": pretrade_risk_storage_payload(stored.evidence),
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "persisted_at": stored.persisted_at.isoformat(),
        "evaluation_only": True,
        "order_submission_allowed": False,
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_pretrade_risk_review_markdown(
    stored: StoredPretradeRiskEvaluation,
) -> str:
    export_pretrade_risk_review_json(stored)
    summary = summarize_pretrade_risk_evaluation(stored)
    evidence = stored.evidence
    lines = [
        "# KIS Virtual Pre-Trade Risk Evaluation Persistence Review",
        "",
        f"- Evaluation: `{evidence.pretrade_risk_id}`",
        f"- P8E source status: **{evidence.status.value}**",
        f"- P8F lifecycle status: **{stored.evaluation_status.value}**",
        f"- Policy: `{evidence.policy_id}` / version `{evidence.policy_version}`",
        f"- Candidate drafts: {len(evidence.candidates)}",
        f"- Batch notional (KRW): {evidence.batch_notional_krw}",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        "- Evaluation only: true",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Check results",
        "",
    ]
    lines.extend(
        f"- {item.check_name}: evaluated={str(item.evaluated).lower()}, "
        f"passed={str(item.passed).lower()} ({item.reason_code})"
        for item in evidence.check_results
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
