"""Fail-closed P7C persistence and downstream-readiness contracts."""

from __future__ import annotations

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.portfolio.kis_virtual_order_simulation_contracts import (
    assert_simulation_safe,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReconciliationStatus,
    SimulationReviewDecision,
    SimulationReviewReadiness,
    StoredVirtualOrderSimulation,
)


class VirtualOrderSimulationPersistenceContractError(RuntimeError):
    """Raised when P7C evidence is unsafe or not downstream-ready."""


def assert_simulation_persistable(result: KisVirtualOrderSimulationResult) -> None:
    try:
        assert_simulation_safe(result)
        assert_paper_ledger_safe(result.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOrderSimulationPersistenceContractError(
            "P7C_SIMULATION_UNSAFE"
        ) from exc
    if result.status != "COMPLETED":
        raise VirtualOrderSimulationPersistenceContractError(
            "P7C_SIMULATION_NOT_COMPLETED"
        )
    if len(result.fills) > 1:
        raise VirtualOrderSimulationPersistenceContractError(
            "P7C_MULTIPLE_FILLS_UNSUPPORTED"
        )
    if any(
        (
            result.submitted,
            result.order_endpoint_called,
            result.signing_endpoint_called,
            result.cash_order_endpoint_called,
            result.oms_submit_attempted,
            result.live_auto_enabled,
            result.kis_real_order_enabled,
        )
    ):
        raise VirtualOrderSimulationPersistenceContractError(
            "P7C_FORBIDDEN_EXECUTION_FLAG"
        )
    if result.ledger.ledger_fingerprint != result.replay_fingerprint:
        raise VirtualOrderSimulationPersistenceContractError(
            "P7C_REPLAY_FINGERPRINT_MISMATCH"
        )


def evaluate_simulation_review_readiness(
    stored: StoredVirtualOrderSimulation,
) -> SimulationReviewReadiness:
    try:
        assert_paper_ledger_safe(stored.model_dump(mode="json"))
    except ValueError:
        return SimulationReviewReadiness.UNSAFE
    if stored.simulation.status != "COMPLETED":
        return SimulationReviewReadiness.UNSAFE
    if not stored.reconciliations or any(
        item.status is SimulationReconciliationStatus.FAIL
        for item in stored.reconciliations
    ):
        return SimulationReviewReadiness.RECONCILIATION_FAILED
    if any(
        item.decision is SimulationReviewDecision.REJECTED for item in stored.reviews
    ):
        return SimulationReviewReadiness.REJECTED
    if not any(
        item.decision is SimulationReviewDecision.APPROVED for item in stored.reviews
    ):
        return SimulationReviewReadiness.MISSING_REVIEW
    return SimulationReviewReadiness.READY


def assert_simulation_downstream_ready(stored: StoredVirtualOrderSimulation) -> None:
    outcome = evaluate_simulation_review_readiness(stored)
    if outcome is not SimulationReviewReadiness.READY:
        raise VirtualOrderSimulationPersistenceContractError(
            f"P7C_SIMULATION_NOT_READY:{outcome.value}"
        )
