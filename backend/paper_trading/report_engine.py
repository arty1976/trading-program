"""P6D daily performance report engine over durable P6C sessions."""

from __future__ import annotations

from datetime import datetime

from backend.paper_trading.performance_metrics import (
    calculate_paper_performance_metrics,
)
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.report_contracts import validate_report_inputs
from backend.paper_trading.report_models import (
    PaperDailyReport,
    paper_daily_report_fingerprint,
)
from backend.paper_trading.session_replay import PaperSessionReplayService


class PaperReportEngineError(RuntimeError):
    """Raised when a durable paper session cannot produce a safe daily report."""


class PaperDailyReportEngine:
    def __init__(
        self,
        repository: PaperLedgerPersistenceRepository,
        replay_service: PaperSessionReplayService | None = None,
    ) -> None:
        self.repository = repository
        self.replay_service = replay_service or PaperSessionReplayService(repository)

    async def build_report(
        self,
        paper_session_id: str,
        *,
        now: datetime,
    ) -> PaperDailyReport:
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperReportEngineError("PAPER_REPORT_TIME_NOT_TIMEZONE_AWARE")
        stored = await self.repository.load_session(paper_session_id)
        replay = await self.replay_service.replay_session(
            paper_session_id,
            now=now,
        )
        validate_report_inputs(stored=stored, replay=replay)
        metrics = calculate_paper_performance_metrics(
            ledger=stored.ledger,
            pnl=stored.pnl,
        )
        payload = {
            "paper_session_id": paper_session_id,
            "as_of_date": stored.ledger.as_of_date,
            "session_started_at": stored.ledger.created_at,
            "session_ended_at": max(
                stored.ledger.updated_at,
                stored.pnl.created_at,
                stored.reconciliation.created_at,
            ),
            "status": "PASS",
            "metrics": metrics.model_dump(mode="json"),
            "reconciliation_status": "PASS",
            "ledger_output_fingerprint": stored.ledger.output_fingerprint,
            "pnl_output_fingerprint": stored.pnl.output_fingerprint,
            "reconciliation_output_fingerprint": (
                stored.reconciliation.output_fingerprint
            ),
            "session_replay_id": replay.replay_id,
            "session_replay_fingerprint": replay.output_fingerprint,
            "reason_codes": [
                "P6B_RECONCILIATION_PASS",
                "P6C_SESSION_REPLAY_PASS",
                "P6D_DAILY_REPORT_PASS",
            ],
            "network_calls": 0,
            "oms_submit_attempted": False,
            "contains_broker_identifiers": False,
        }
        output_fingerprint = paper_daily_report_fingerprint(payload)
        return PaperDailyReport(
            report_id="PDR-" + output_fingerprint[:24],
            generated_at=now,
            output_fingerprint=output_fingerprint,
            **payload,
        )
