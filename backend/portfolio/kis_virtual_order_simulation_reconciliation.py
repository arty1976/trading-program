"""P7C deterministic cash/position/fingerprint reconciliation."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.paper_trading.ledger_models import PaperOrderSide
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    PersistedVirtualOrderSimulation,
    SimulationReconciliationStatus,
    VirtualOrderSimulationReconciliation,
    simulation_reconciliation_fingerprint,
)


def reconcile_virtual_order_simulation(
    result: KisVirtualOrderSimulationResult,
    persisted: PersistedVirtualOrderSimulation,
    *,
    now: datetime,
) -> VirtualOrderSimulationReconciliation:
    """Compare independently derived fill deltas with the persisted ledger row."""
    expected_cash = sum(
        (item.net_cash_impact_krw for item in result.fills), Decimal("0")
    )
    expected_filled = sum(item.quantity for item in result.fills)
    direction = 1 if result.side is PaperOrderSide.BUY else -1
    expected_position = direction * expected_filled

    reasons: list[str] = []
    if expected_cash != persisted.cash_impact_krw:
        reasons.append("CASH_DELTA_MISMATCH")
    if expected_position != persisted.position_delta_quantity:
        reasons.append("POSITION_DELTA_MISMATCH")
    if result.ledger.ledger_fingerprint != persisted.ledger_fingerprint:
        reasons.append("LEDGER_FINGERPRINT_MISMATCH")
    if result.replay_fingerprint != persisted.replay_fingerprint:
        reasons.append("REPLAY_FINGERPRINT_MISMATCH")
    if persisted.ledger_fingerprint != persisted.replay_fingerprint:
        if "LEDGER_FINGERPRINT_MISMATCH" not in reasons:
            reasons.append("LEDGER_FINGERPRINT_MISMATCH")
        if "REPLAY_FINGERPRINT_MISMATCH" not in reasons:
            reasons.append("REPLAY_FINGERPRINT_MISMATCH")

    status = (
        SimulationReconciliationStatus.FAIL
        if reasons
        else SimulationReconciliationStatus.PASS
    )
    if not reasons:
        reasons = ["RECONCILIATION_PASS"]
    payload = {
        "simulation_result_id": result.simulation_id,
        "status": status.value,
        "cash_delta_expected_krw": expected_cash,
        "cash_delta_actual_krw": persisted.cash_impact_krw,
        "position_delta_expected_quantity": expected_position,
        "position_delta_actual_quantity": persisted.position_delta_quantity,
        "ledger_fingerprint": persisted.ledger_fingerprint,
        "replay_fingerprint": persisted.replay_fingerprint,
        "reason_codes": sorted(reasons),
    }
    fingerprint = simulation_reconciliation_fingerprint(payload)
    return VirtualOrderSimulationReconciliation(
        reconciliation_id="VOR-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        created_at=now,
        **payload,
    )
