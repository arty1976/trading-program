from __future__ import annotations

from decimal import Decimal

from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReconciliationStatus,
)
from backend.portfolio.kis_virtual_order_simulation_reconciliation import (
    reconcile_virtual_order_simulation,
)
from backend.tests.p7c_fixtures import P7C_NOW, persisted_simulation, simulation_result


def test_cash_and_position_reconcile_pass():
    reconciled = reconcile_virtual_order_simulation(
        simulation_result(), persisted_simulation(), now=P7C_NOW
    )
    assert reconciled.status is SimulationReconciliationStatus.PASS
    assert reconciled.reason_codes == ["RECONCILIATION_PASS"]


def test_cash_delta_mismatch_fails_closed():
    persisted = persisted_simulation().model_copy(
        update={"cash_impact_krw": persisted_simulation().cash_impact_krw + Decimal("1")}
    )
    reconciled = reconcile_virtual_order_simulation(
        simulation_result(), persisted, now=P7C_NOW
    )
    assert reconciled.status is SimulationReconciliationStatus.FAIL
    assert "CASH_DELTA_MISMATCH" in reconciled.reason_codes


def test_position_delta_mismatch_fails_closed():
    persisted = persisted_simulation().model_copy(
        update={"position_delta_quantity": persisted_simulation().position_delta_quantity + 1}
    )
    reconciled = reconcile_virtual_order_simulation(
        simulation_result(), persisted, now=P7C_NOW
    )
    assert reconciled.status is SimulationReconciliationStatus.FAIL
    assert "POSITION_DELTA_MISMATCH" in reconciled.reason_codes


def test_ledger_and_replay_fingerprint_mismatch_fails_closed():
    persisted = persisted_simulation().model_copy(
        update={"ledger_fingerprint": "f" * 64, "replay_fingerprint": "f" * 64}
    )
    reconciled = reconcile_virtual_order_simulation(
        simulation_result(), persisted, now=P7C_NOW
    )
    assert reconciled.status is SimulationReconciliationStatus.FAIL
    assert "LEDGER_FINGERPRINT_MISMATCH" in reconciled.reason_codes
    assert "REPLAY_FINGERPRINT_MISMATCH" in reconciled.reason_codes
