"""Deterministic P7G plans and runs shared by tests."""

from backend.portfolio.kis_virtual_batch_execution_models import ExecutionRollbackPolicy
from backend.portfolio.kis_virtual_batch_execution_persistence_models import BatchPaperFillMode
from backend.portfolio.kis_virtual_batch_paper_runner import run_virtual_batch_paper_plan
from backend.tests.p7a_fixtures import NOW
from backend.tests.p7f_fixtures import plan


P7G_NOW = NOW


def execution_plan(*, best_effort: bool = False):
    rollback = (
        ExecutionRollbackPolicy.BEST_EFFORT
        if best_effort
        else ExecutionRollbackPolicy.ALL_OR_NONE
    )
    return plan(rollback_policy=rollback)


def completed_run():
    return run_virtual_batch_paper_plan(
        execution_plan(), fill_mode=BatchPaperFillMode.FULL, now=P7G_NOW
    )
