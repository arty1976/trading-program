from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.db.base import Base
from backend.portfolio.kis_virtual_batch_execution_persistence_contracts import (
    VirtualBatchExecutionPersistenceContractError,
    assert_execution_plan_persistable,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperRunStatus,
    KisVirtualBatchPaperRun,
)
from backend.tests.p7g_fixtures import completed_run, execution_plan


def test_plan_created_and_completed_run_are_safe():
    plan = execution_plan()
    run = completed_run()
    assert plan.status == "PLAN_CREATED"
    assert run.status is BatchPaperRunStatus.COMPLETED
    assert run.submitted is False
    assert run.order_endpoint_called is False
    assert run.signing_endpoint_called is False
    assert run.cash_order_endpoint_called is False
    assert run.oms_submit_attempted is False


def test_non_created_plan_is_rejected():
    unsafe = execution_plan().model_copy(update={"status": "DRAFT"})
    with pytest.raises(VirtualBatchExecutionPersistenceContractError):
        assert_execution_plan_persistable(unsafe)


def test_paper_run_forbids_secret_and_broker_fields():
    payload = completed_run().model_dump(mode="python")
    payload["broker_order_id"] = "broker-123"
    with pytest.raises(ValidationError):
        KisVirtualBatchPaperRun.model_validate(payload)


def test_p7g_tables_registered():
    expected = {
        "kis_virtual_batch_execution_plans",
        "kis_virtual_batch_execution_plan_items",
        "kis_virtual_batch_paper_runs",
        "kis_virtual_batch_paper_run_items",
    }
    assert expected <= set(Base.metadata.tables)
