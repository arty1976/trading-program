from datetime import timedelta

import pytest
from pydantic import ValidationError

from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
    PaperReconciliationError,
    assert_paper_reconciliation_pass,
)
from backend.paper_trading.reconciliation_models import (
    InvariantAudit,
    ReconciliationStatus,
)


def test_pass_reconciliation_models_have_deterministic_ids(p6b_bundle):
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )

    assert result.status is ReconciliationStatus.PASS
    assert result.reconciliation_id == "REC-" + result.output_fingerprint[:24]
    assert result.invariant_audit.audit_id == (
        "INV-" + result.invariant_audit.output_fingerprint[:24]
    )
    assert result.replay_audit.replay_id == (
        "RPL-" + result.replay_audit.output_fingerprint[:24]
    )
    assert result.network_calls == 0
    assert result.oms_submit_attempted is False


def test_pass_reconciliation_can_cross_contract(p6b_bundle):
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    assert_paper_reconciliation_pass(result)


def test_failed_reconciliation_is_fail_closed(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(
        update={"cash_balance_krw": -1}
    )
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=ledger,
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    assert result.status is ReconciliationStatus.FAIL
    with pytest.raises(PaperReconciliationError, match="NEGATIVE_CASH"):
        assert_paper_reconciliation_pass(result)


def test_pass_invariant_audit_rejects_findings(p6b_bundle):
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    payload = result.invariant_audit.model_dump(mode="python")
    payload["findings"] = [
        {
            "code": "CASH_MISMATCH",
            "detail": "forced finding",
        }
    ]
    with pytest.raises(ValidationError, match="PASS invariant audit"):
        InvariantAudit.model_validate(payload)


def test_reconciliation_requires_timezone_aware_time(p6b_bundle):
    naive = (p6b_bundle["now"] + timedelta(seconds=1)).replace(tzinfo=None)
    with pytest.raises(PaperReconciliationError, match="TIME_NOT_TIMEZONE_AWARE"):
        PaperLedgerReconciliationEngine().reconcile(
            ledger=p6b_bundle["ledger"],
            pnl=p6b_bundle["pnl"],
            now=naive,
        )
