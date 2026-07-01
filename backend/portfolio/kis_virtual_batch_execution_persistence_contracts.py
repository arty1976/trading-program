"""P7G persistence and paper-run fail-closed contracts."""

from __future__ import annotations

from backend.portfolio.kis_virtual_batch_execution_contracts import assert_execution_plan_safe
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
    kis_virtual_batch_execution_replay_fingerprint,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    KisVirtualBatchPaperRun,
)
from backend.portfolio.kis_virtual_batch_paper_reconciliation import (
    reconcile_virtual_batch_paper_run,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


class VirtualBatchExecutionPersistenceContractError(RuntimeError):
    """Raised when P7G plan/run evidence is unsafe."""


def assert_execution_plan_persistable(plan: KisVirtualBatchExecutionPlan) -> None:
    try:
        assert_execution_plan_safe(plan)
        assert_virtual_order_safe(plan.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualBatchExecutionPersistenceContractError("P7G_PLAN_UNSAFE") from exc
    if plan.status != "PLAN_CREATED":
        raise VirtualBatchExecutionPersistenceContractError("P7G_PLAN_NOT_CREATED")
    if kis_virtual_batch_execution_replay_fingerprint(plan) != plan.replay_fingerprint:
        raise VirtualBatchExecutionPersistenceContractError("P7G_PLAN_REPLAY_MISMATCH")


def assert_paper_run_persistable(
    plan: KisVirtualBatchExecutionPlan, run: KisVirtualBatchPaperRun
) -> None:
    try:
        validated = KisVirtualBatchPaperRun.model_validate(run.model_dump(mode="python"))
        assert_virtual_order_safe(validated.model_dump(mode="json"))
        reconcile_virtual_batch_paper_run(plan, validated)
    except Exception as exc:
        raise VirtualBatchExecutionPersistenceContractError("P7G_RUN_UNSAFE") from exc
    if any(
        (
            run.submitted,
            run.order_endpoint_called,
            run.signing_endpoint_called,
            run.cash_order_endpoint_called,
            run.oms_submit_attempted,
            run.live_auto_enabled,
            run.kis_real_order_enabled,
        )
    ):
        raise VirtualBatchExecutionPersistenceContractError("P7G_EXECUTION_FLAG_FORBIDDEN")
