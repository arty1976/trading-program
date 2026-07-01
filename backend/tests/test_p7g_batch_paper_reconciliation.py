from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_batch_paper_reconciliation import (
    VirtualBatchPaperReconciliationError,
    reconcile_virtual_batch_paper_run,
)
from backend.tests.p7g_fixtures import completed_run, execution_plan


def test_cash_position_and_replay_reconcile():
    result = reconcile_virtual_batch_paper_run(execution_plan(), completed_run())
    assert result.status == "PASS"
    assert result.cash_expected_krw == result.cash_actual_krw
    assert result.position_expected == result.position_actual
    assert result.ledger_fingerprint == result.replay_fingerprint


def test_cash_mismatch_fails_closed():
    run = completed_run().model_copy(update={"total_cash_impact_krw": 0})
    with pytest.raises(VirtualBatchPaperReconciliationError, match="CASH_AGGREGATE_MISMATCH"):
        reconcile_virtual_batch_paper_run(execution_plan(), run)


def test_replay_fingerprint_mismatch_fails_closed():
    run = completed_run().model_copy(update={"replay_fingerprint": "f" * 64})
    with pytest.raises(VirtualBatchPaperReconciliationError, match="LEDGER_REPLAY"):
        reconcile_virtual_batch_paper_run(execution_plan(), run)
