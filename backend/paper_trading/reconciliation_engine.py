"""Fail-closed P6B paper ledger reconciliation orchestrator."""

from __future__ import annotations

from datetime import datetime

from backend.paper_trading.invariant_checks import check_ledger_invariants
from backend.paper_trading.ledger_models import PaperLedgerSnapshot, PaperPnLSnapshot
from backend.paper_trading.reconciliation_models import (
    InvariantAudit,
    PaperReconciliationResult,
    ReconciliationStatus,
    invariant_audit_fingerprint,
    reconciliation_result_fingerprint,
)
from backend.paper_trading.replay_audit import PaperLedgerReplayAuditor


class PaperReconciliationError(RuntimeError):
    """Raised when a caller attempts to consume a failed reconciliation."""


class PaperLedgerReconciliationEngine:
    def __init__(self, replay_auditor: PaperLedgerReplayAuditor | None = None) -> None:
        self.replay_auditor = replay_auditor or PaperLedgerReplayAuditor()

    def reconcile(
        self,
        *,
        ledger: PaperLedgerSnapshot,
        pnl: PaperPnLSnapshot,
        now: datetime,
    ) -> PaperReconciliationResult:
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperReconciliationError("PAPER_RECONCILIATION_TIME_NOT_TIMEZONE_AWARE")
        findings = check_ledger_invariants(ledger=ledger, pnl=pnl)
        audit_status = (
            ReconciliationStatus.PASS
            if not findings
            else ReconciliationStatus.FAIL
        )
        audit_payload = {
            "ledger_id": ledger.ledger_id,
            "as_of_date": ledger.as_of_date,
            "status": audit_status,
            "ledger_output_fingerprint": ledger.output_fingerprint,
            "pnl_output_fingerprint": pnl.output_fingerprint,
            "checked_order_count": len(ledger.orders),
            "checked_fill_count": len(ledger.fills),
            "checked_position_count": len(ledger.positions),
            "findings": findings,
            "network_calls": 0,
            "oms_submit_attempted": False,
        }
        audit_fingerprint = invariant_audit_fingerprint(audit_payload)
        invariant_audit = InvariantAudit(
            audit_id="INV-" + audit_fingerprint[:24],
            ledger_id=ledger.ledger_id,
            as_of_date=ledger.as_of_date,
            created_at=now,
            status=audit_status,
            ledger_output_fingerprint=ledger.output_fingerprint,
            pnl_output_fingerprint=pnl.output_fingerprint,
            checked_order_count=len(ledger.orders),
            checked_fill_count=len(ledger.fills),
            checked_position_count=len(ledger.positions),
            findings=findings,
            output_fingerprint=audit_fingerprint,
        )
        replay_audit = self.replay_auditor.audit(ledger=ledger, pnl=pnl, now=now)
        status = (
            ReconciliationStatus.PASS
            if invariant_audit.status is ReconciliationStatus.PASS
            and replay_audit.status is ReconciliationStatus.PASS
            else ReconciliationStatus.FAIL
        )
        result_payload = {
            "ledger_id": ledger.ledger_id,
            "status": status,
            "invariant_audit": invariant_audit,
            "replay_audit": replay_audit,
            "network_calls": 0,
            "oms_submit_attempted": False,
        }
        output_fingerprint = reconciliation_result_fingerprint(result_payload)
        return PaperReconciliationResult(
            reconciliation_id="REC-" + output_fingerprint[:24],
            ledger_id=ledger.ledger_id,
            created_at=now,
            status=status,
            invariant_audit=invariant_audit,
            replay_audit=replay_audit,
            output_fingerprint=output_fingerprint,
        )


def assert_paper_reconciliation_pass(result: PaperReconciliationResult) -> None:
    if result.status is not ReconciliationStatus.PASS:
        codes = sorted(
            {
                finding.code.value
                for finding in result.invariant_audit.findings
            }
            | {code.value for code in result.replay_audit.reason_codes}
        )
        raise PaperReconciliationError(
            "PAPER_RECONCILIATION_FAILED:" + ",".join(codes)
        )
