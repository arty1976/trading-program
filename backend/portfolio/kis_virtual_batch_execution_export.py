"""P7G secret-safe JSON/Markdown export."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_batch_execution_persistence_contracts import (
    assert_execution_plan_persistable,
    assert_paper_run_persistable,
)
from backend.portfolio.kis_virtual_batch_execution_models import KisVirtualBatchExecutionPlan
from backend.portfolio.kis_virtual_batch_execution_persistence_models import KisVirtualBatchPaperRun
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


def export_batch_paper_run_json(
    plan: KisVirtualBatchExecutionPlan, run: KisVirtualBatchPaperRun
) -> dict[str, Any]:
    assert_execution_plan_persistable(plan)
    assert_paper_run_persistable(plan, run)
    bundle = {
        "schema_version": "p7g.v1",
        "execution_plan": plan.model_dump(mode="json"),
        "paper_run": run.model_dump(mode="json"),
    }
    assert_virtual_order_safe(bundle)
    return bundle


def render_batch_paper_run_markdown(
    plan: KisVirtualBatchExecutionPlan, run: KisVirtualBatchPaperRun
) -> str:
    export_batch_paper_run_json(plan, run)
    lines = [
        "# KIS Virtual Batch Paper Run",
        "",
        f"- Execution plan: `{plan.execution_plan_id}`",
        f"- Paper run: `{run.paper_run_id}`",
        f"- Paper session: `{run.paper_session_id}`",
        f"- Status: **{run.status.value}**",
        f"- Rollback policy: {run.rollback_policy.value}",
        f"- Executed / failed / skipped: {run.executed_count} / {run.failed_count} / {run.skipped_count}",
        f"- Cash impact (KRW): {run.total_cash_impact_krw}",
        f"- Ledger/replay fingerprint: `{run.ledger_fingerprint}`",
        "- Submitted: false",
        "- Order/signing/cash-order endpoints called: false",
        "- OMS submit attempted: false",
        "",
        "## Ordered results",
        "",
    ]
    for item in run.items:
        lines.append(f"- [{item.item_index}] `{item.planned_order_ref}`: {item.status.value}")
    lines.append("")
    return "\n".join(lines)
