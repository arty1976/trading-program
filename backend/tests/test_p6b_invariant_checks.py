from decimal import Decimal

import pytest

from backend.paper_trading.invariant_checks import check_ledger_invariants
from backend.paper_trading.ledger_models import PaperOrderStatus
from backend.paper_trading.reconciliation_models import InvariantCode


def _codes(ledger, pnl):
    return {
        finding.code
        for finding in check_ledger_invariants(ledger=ledger, pnl=pnl)
    }


def test_valid_ledger_has_no_invariant_findings(p6b_bundle):
    assert _codes(p6b_bundle["ledger"], p6b_bundle["pnl"]) == set()


def test_orphan_fill_is_blocked(p6b_bundle):
    fill = p6b_bundle["ledger"].fills[0].model_copy(
        update={"paper_order_id": "PO-" + "f" * 24}
    )
    ledger = p6b_bundle["ledger"].model_copy(update={"fills": [fill]})
    assert InvariantCode.ORPHAN_FILL in _codes(ledger, p6b_bundle["pnl"])


def test_duplicate_fill_id_is_blocked(p6b_bundle):
    fill = p6b_bundle["ledger"].fills[0]
    ledger = p6b_bundle["ledger"].model_copy(update={"fills": [fill, fill]})
    assert InvariantCode.DUPLICATE_FILL_ID in _codes(ledger, p6b_bundle["pnl"])


def test_overfill_is_blocked(p6b_bundle):
    fill = p6b_bundle["ledger"].fills[0].model_copy(update={"quantity": 100})
    ledger = p6b_bundle["ledger"].model_copy(update={"fills": [fill]})
    assert InvariantCode.OVERFILL in _codes(ledger, p6b_bundle["pnl"])


def test_fill_sequence_gap_is_blocked(p6b_bundle):
    fill = p6b_bundle["ledger"].fills[0].model_copy(update={"fill_sequence": 2})
    ledger = p6b_bundle["ledger"].model_copy(update={"fills": [fill]})
    assert InvariantCode.FILL_SEQUENCE_INVALID in _codes(
        ledger,
        p6b_bundle["pnl"],
    )


def test_invalid_order_status_is_blocked(p6b_bundle):
    order = p6b_bundle["ledger"].orders[0].model_copy(
        update={"status": PaperOrderStatus.ACTIVE}
    )
    ledger = p6b_bundle["ledger"].model_copy(update={"orders": [order]})
    assert InvariantCode.ORDER_STATUS_INVALID in _codes(
        ledger,
        p6b_bundle["pnl"],
    )


def test_negative_cash_is_blocked(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(update={"cash_balance_krw": -1})
    codes = _codes(ledger, p6b_bundle["pnl"])
    assert InvariantCode.NEGATIVE_CASH in codes
    assert InvariantCode.CASH_MISMATCH in codes


def test_negative_position_is_blocked(p6b_bundle):
    position = p6b_bundle["ledger"].positions[0].model_copy(
        update={"quantity": -1}
    )
    ledger = p6b_bundle["ledger"].model_copy(update={"positions": [position]})
    assert InvariantCode.NEGATIVE_POSITION in _codes(
        ledger,
        p6b_bundle["pnl"],
    )


def test_cash_and_cost_mismatch_are_blocked(p6b_bundle):
    ledger = p6b_bundle["ledger"].model_copy(
        update={
            "cash_balance_krw": p6b_bundle["ledger"].cash_balance_krw + 1,
            "total_commission_krw": Decimal("0"),
        }
    )
    codes = _codes(ledger, p6b_bundle["pnl"])
    assert InvariantCode.CASH_MISMATCH in codes
    assert InvariantCode.COST_MISMATCH in codes


def test_position_mismatch_is_blocked(p6b_bundle):
    position = p6b_bundle["ledger"].positions[0].model_copy(
        update={"average_cost_krw": Decimal("1")}
    )
    ledger = p6b_bundle["ledger"].model_copy(update={"positions": [position]})
    assert InvariantCode.POSITION_MISMATCH in _codes(
        ledger,
        p6b_bundle["pnl"],
    )


def test_pnl_mismatch_is_blocked(p6b_bundle):
    pnl = p6b_bundle["pnl"].model_copy(
        update={"unrealized_pnl_krw": Decimal("999")}
    )
    codes = _codes(p6b_bundle["ledger"], pnl)
    assert InvariantCode.UNREALIZED_PNL_MISMATCH in codes
    assert InvariantCode.PNL_FINGERPRINT_MISMATCH in codes


@pytest.mark.parametrize(
    "field",
    ["output_fingerprint", "lineage_fingerprint"],
)
def test_ledger_fingerprint_tampering_is_blocked(p6b_bundle, field):
    ledger = p6b_bundle["ledger"].model_copy(update={field: "0" * 64})
    assert InvariantCode.LEDGER_FINGERPRINT_MISMATCH in _codes(
        ledger,
        p6b_bundle["pnl"],
    )
