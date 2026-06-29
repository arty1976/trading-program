"""Fail-closed contracts for P6C durable paper-session persistence."""

from __future__ import annotations

from backend.paper_trading.ledger_models import (
    PaperLedgerSnapshot,
    PaperPnLSnapshot,
    assert_paper_ledger_safe,
)
from backend.paper_trading.persistence_models import (
    PaperSessionPersistenceReceipt,
    PaperSessionReplayResult,
    PaperSessionReplayStatus,
    calculate_paper_session_id,
)
from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
    assert_paper_reconciliation_pass,
)
from backend.paper_trading.reconciliation_models import PaperReconciliationResult


class PaperPersistenceContractError(RuntimeError):
    """Raised when persistence or replay evidence violates the P6C boundary."""


def validate_persistence_inputs(
    *,
    ledger: PaperLedgerSnapshot,
    pnl: PaperPnLSnapshot,
    reconciliation: PaperReconciliationResult,
) -> str:
    try:
        validated_ledger = PaperLedgerSnapshot.model_validate(
            ledger.model_dump(mode="python")
        )
        validated_pnl = PaperPnLSnapshot.model_validate(pnl.model_dump(mode="python"))
        validated_reconciliation = PaperReconciliationResult.model_validate(
            reconciliation.model_dump(mode="python")
        )
        assert_paper_ledger_safe(validated_ledger.model_dump(mode="json"))
        assert_paper_ledger_safe(validated_pnl.model_dump(mode="json"))
        assert_paper_ledger_safe(validated_reconciliation.model_dump(mode="json"))
        assert_paper_reconciliation_pass(validated_reconciliation)
    except Exception as exc:
        raise PaperPersistenceContractError(
            f"PAPER_PERSISTENCE_INPUT_INVALID:{type(exc).__name__}"
        ) from exc

    if validated_pnl.ledger_id != validated_ledger.ledger_id:
        raise PaperPersistenceContractError("PAPER_PERSISTENCE_PNL_LEDGER_MISMATCH")
    if (
        validated_pnl.ledger_output_fingerprint
        != validated_ledger.output_fingerprint
    ):
        raise PaperPersistenceContractError("PAPER_PERSISTENCE_PNL_LINEAGE_MISMATCH")
    if validated_reconciliation.ledger_id != validated_ledger.ledger_id:
        raise PaperPersistenceContractError(
            "PAPER_PERSISTENCE_RECONCILIATION_LEDGER_MISMATCH"
        )
    if (
        validated_reconciliation.invariant_audit.ledger_output_fingerprint
        != validated_ledger.output_fingerprint
        or validated_reconciliation.invariant_audit.pnl_output_fingerprint
        != validated_pnl.output_fingerprint
    ):
        raise PaperPersistenceContractError(
            "PAPER_PERSISTENCE_RECONCILIATION_LINEAGE_MISMATCH"
        )

    recomputed = PaperLedgerReconciliationEngine().reconcile(
        ledger=validated_ledger,
        pnl=validated_pnl,
        now=validated_reconciliation.created_at,
    )
    if recomputed.output_fingerprint != validated_reconciliation.output_fingerprint:
        raise PaperPersistenceContractError(
            "PAPER_PERSISTENCE_RECONCILIATION_FINGERPRINT_MISMATCH"
        )
    return calculate_paper_session_id(
        ledger=validated_ledger,
        pnl=validated_pnl,
        reconciliation=validated_reconciliation,
    )


def assert_persistence_receipt_pass(receipt: PaperSessionPersistenceReceipt) -> None:
    try:
        PaperSessionPersistenceReceipt.model_validate(receipt.model_dump(mode="python"))
    except Exception as exc:
        raise PaperPersistenceContractError(
            "PAPER_PERSISTENCE_RECEIPT_INVALID"
        ) from exc


def assert_session_replay_pass(result: PaperSessionReplayResult) -> None:
    if result.status is not PaperSessionReplayStatus.PASS:
        raise PaperPersistenceContractError(
            "PAPER_SESSION_REPLAY_FAILED:" + ",".join(result.reason_codes)
        )
    try:
        PaperSessionReplayResult.model_validate(result.model_dump(mode="python"))
    except Exception as exc:
        raise PaperPersistenceContractError("PAPER_SESSION_REPLAY_INVALID") from exc
