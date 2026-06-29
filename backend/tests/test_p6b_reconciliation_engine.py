from decimal import Decimal

from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
)
from backend.paper_trading.reconciliation_models import (
    InvariantCode,
    ReconciliationStatus,
)


def test_reconciliation_passes_all_ledger_domains(p6b_bundle):
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )

    assert result.status is ReconciliationStatus.PASS
    assert result.invariant_audit.checked_order_count == 1
    assert result.invariant_audit.checked_fill_count == 1
    assert result.invariant_audit.checked_position_count == 1
    assert result.invariant_audit.findings == []
    assert result.network_calls == 0
    assert result.oms_submit_attempted is False


def test_reconciliation_aggregates_failures_without_raising(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(
        update={
            "cash_balance_krw": -1,
            "total_commission_krw": Decimal("0"),
        }
    )
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=ledger,
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    codes = {finding.code for finding in result.invariant_audit.findings}

    assert result.status is ReconciliationStatus.FAIL
    assert InvariantCode.NEGATIVE_CASH in codes
    assert InvariantCode.COST_MISMATCH in codes


def test_same_input_produces_same_reconciliation_fingerprint(p6b_bundle):
    engine = PaperLedgerReconciliationEngine()
    first = engine.reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    second = engine.reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )

    assert first.output_fingerprint == second.output_fingerprint
    assert first.reconciliation_id == second.reconciliation_id


def test_pnl_linkage_mismatch_fails_reconciliation(p6b_bundle):
    pnl = p6b_bundle["pnl"].model_copy(
        update={"ledger_output_fingerprint": "f" * 64}
    )
    result = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=pnl,
        now=p6b_bundle["now"],
    )
    codes = {finding.code for finding in result.invariant_audit.findings}
    assert result.status is ReconciliationStatus.FAIL
    assert InvariantCode.PNL_LEDGER_MISMATCH in codes
