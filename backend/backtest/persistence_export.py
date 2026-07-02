"""P8I operator review helpers and secret-safe persistence-review exports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.backtest.walkforward_models import assert_walkforward_safe
from backend.backtest.persistence_contracts import (
    assert_walkforward_evidence_persistable,
)
from backend.backtest.persistence_models import (
    KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION,
    StoredWalkForwardEvidence,
    WalkForwardReview,
    WalkForwardReviewDecision,
    walkforward_evidence_storage_payload,
)
from backend.backtest.persistence_repository import WalkForwardRepository


async def submit_walkforward_review(
    repository: WalkForwardRepository,
    *,
    walkforward_id: str,
    operator_name: str,
    decision: WalkForwardReviewDecision | str,
    reason: str,
    now: datetime,
) -> WalkForwardReview:
    return await repository.record_review(
        walkforward_id,
        operator_name=operator_name,
        decision=decision,
        reason=reason,
        now=now,
    )


def summarize_walkforward_evidence(stored: StoredWalkForwardEvidence) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "walkforward_id": evidence.walkforward_id,
        "source_status": evidence.status.value,
        "evidence_status": stored.evidence_status.value,
        "split_mode": evidence.split_mode.value,
        "valid_split_count": evidence.valid_split_count,
        "mean_oos_sharpe": str(evidence.mean_oos_sharpe),
        "oos_positive_split_ratio": str(evidence.oos_positive_split_ratio),
        "fragile_axis_count": evidence.fragile_axis_count,
        "config_fingerprint": evidence.config_fingerprint,
        "dataset_fingerprint": evidence.dataset_fingerprint,
        "approved_count": sum(
            item.decision is WalkForwardReviewDecision.APPROVED for item in stored.reviews
        ),
        "rejected_count": sum(
            item.decision is WalkForwardReviewDecision.REJECTED for item in stored.reviews
        ),
        "analysis_only": True,
        "order_submission_allowed": False,
        "submitted": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }


def export_walkforward_review_json(stored: StoredWalkForwardEvidence) -> dict[str, Any]:
    assert_walkforward_evidence_persistable(stored.evidence)
    payload = {
        "schema_version": KIS_BACKTEST_PERSISTENCE_SCHEMA_VERSION,
        "summary": summarize_walkforward_evidence(stored),
        "walkforward_evidence": walkforward_evidence_storage_payload(stored.evidence),
        "reviews": [item.model_dump(mode="json") for item in stored.reviews],
        "persisted_at": stored.persisted_at.isoformat(),
        "analysis_only": True,
        "order_submission_allowed": False,
    }
    assert_walkforward_safe(payload)
    return payload


def render_walkforward_review_markdown(stored: StoredWalkForwardEvidence) -> str:
    export_walkforward_review_json(stored)
    summary = summarize_walkforward_evidence(stored)
    evidence = stored.evidence
    lines = [
        "# P8I Walk-Forward Persistence Review",
        "",
        f"- Walk-forward: `{evidence.walkforward_id}`",
        f"- P8J source status: **{evidence.status.value}**",
        f"- P8I lifecycle status: **{stored.evidence_status.value}**",
        f"- Split mode: `{evidence.split_mode.value}`",
        f"- Valid splits: `{evidence.valid_split_count}`",
        f"- Mean OOS Sharpe: `{evidence.mean_oos_sharpe}`",
        f"- OOS positive split ratio: `{evidence.oos_positive_split_ratio}`",
        f"- Fragile axes: `{evidence.fragile_axis_count}`",
        f"- Config / dataset fingerprint: `{evidence.config_fingerprint}` / `{evidence.dataset_fingerprint}`",
        f"- Approved / rejected reviews: {summary['approved_count']} / {summary['rejected_count']}",
        "- Analysis only: true",
        "- Order submission allowed: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Splits",
        "",
        "| Split | Test window | IS Sharpe | OOS Sharpe | OOS+ |",
        "|---:|---|---:|---:|:---:|",
    ]
    lines.extend(
        f"| {split.split_index} | {split.test_start}→{split.test_end} | "
        f"{split.train_metrics.sharpe} | {split.test_metrics.sharpe} | "
        f"{str(split.oos_positive).lower()} |"
        for split in evidence.splits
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
    lines.append("This report is fixture-only robustness evidence and grants no order permission.")
    lines.append("")
    return "\n".join(lines)
