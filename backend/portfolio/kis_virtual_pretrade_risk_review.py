"""P8F operator review and status summary services."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.portfolio.kis_virtual_pretrade_risk_persistence_models import (
    PretradeRiskReview,
    PretradeRiskReviewDecision,
    StoredPretradeRiskEvaluation,
)
from backend.portfolio.kis_virtual_pretrade_risk_repository import (
    VirtualPretradeRiskRepository,
)


async def submit_pretrade_risk_review(
    repository: VirtualPretradeRiskRepository,
    *,
    evaluation_id: str,
    operator_name: str,
    decision: PretradeRiskReviewDecision | str,
    reason: str,
    now: datetime,
) -> PretradeRiskReview:
    return await repository.record_review(
        evaluation_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )


def summarize_pretrade_risk_evaluation(
    stored: StoredPretradeRiskEvaluation,
) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "evaluation_id": evidence.pretrade_risk_id,
        "source_status": evidence.status.value,
        "evaluation_status": stored.evaluation_status.value,
        "policy_id": evidence.policy_id,
        "policy_version": evidence.policy_version,
        "candidate_count": len(evidence.candidates),
        "batch_notional_krw": str(evidence.batch_notional_krw),
        "reason_codes": list(evidence.reason_codes),
        "approved_count": sum(
            item.decision is PretradeRiskReviewDecision.APPROVED
            for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is PretradeRiskReviewDecision.REJECTED
            for item in stored.reviews
        ),
        "evaluation_only": True,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
