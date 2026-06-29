"""Fail-closed P6D report input and output contracts."""

from __future__ import annotations

from backend.paper_trading.ledger_models import assert_paper_ledger_safe
from backend.paper_trading.persistence_contracts import (
    assert_session_replay_pass,
    validate_persistence_inputs,
)
from backend.paper_trading.persistence_models import (
    PaperSessionReplayResult,
    StoredPaperSession,
)
from backend.paper_trading.reconciliation_models import ReconciliationStatus
from backend.paper_trading.report_models import PaperDailyReport


class PaperReportContractError(RuntimeError):
    """Raised when a report input or output violates the P6D safety contract."""


def validate_report_inputs(
    *,
    stored: StoredPaperSession,
    replay: PaperSessionReplayResult,
) -> None:
    try:
        assert_paper_ledger_safe(stored.model_dump(mode="json"))
        assert_paper_ledger_safe(replay.model_dump(mode="json"))
        assert_session_replay_pass(replay)
    except Exception as exc:
        raise PaperReportContractError("PAPER_REPORT_INPUT_INVALID") from exc
    if stored.reconciliation.status is not ReconciliationStatus.PASS:
        raise PaperReportContractError("PAPER_REPORT_RECONCILIATION_NOT_PASS")
    if stored.paper_session_id != replay.paper_session_id:
        raise PaperReportContractError("PAPER_REPORT_SESSION_LINEAGE_MISMATCH")
    if stored.counts != replay.counts:
        raise PaperReportContractError("PAPER_REPORT_SESSION_COUNT_MISMATCH")
    if (
        stored.ledger.output_fingerprint != replay.source_ledger_fingerprint
        or stored.pnl.output_fingerprint != replay.source_pnl_fingerprint
        or stored.reconciliation.output_fingerprint
        != replay.source_reconciliation_fingerprint
    ):
        raise PaperReportContractError("PAPER_REPORT_REPLAY_LINEAGE_MISMATCH")
    expected_session_id = validate_persistence_inputs(
        ledger=stored.ledger,
        pnl=stored.pnl,
        reconciliation=stored.reconciliation,
    )
    if expected_session_id != stored.paper_session_id:
        raise PaperReportContractError("PAPER_REPORT_SESSION_ID_MISMATCH")


def assert_paper_daily_report_pass(report: PaperDailyReport) -> None:
    try:
        PaperDailyReport.model_validate(report.model_dump(mode="python"))
    except Exception as exc:
        raise PaperReportContractError("PAPER_DAILY_REPORT_INVALID") from exc
