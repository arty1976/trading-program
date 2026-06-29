"""Deterministic replay of normalized paper-session data loaded from the DB."""

from __future__ import annotations

from datetime import datetime

from backend.paper_trading.persistence_models import (
    PaperSessionReplayResult,
    PaperSessionReplayStatus,
    session_replay_fingerprint,
)
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.pnl_engine import PaperPnLEngine
from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
)
from backend.paper_trading.replay_audit import PaperLedgerReplayAuditor


class PaperSessionReplayError(RuntimeError):
    """Raised when a durable paper session cannot be replayed safely."""


class PaperSessionReplayService:
    def __init__(
        self,
        repository: PaperLedgerPersistenceRepository,
        replay_auditor: PaperLedgerReplayAuditor | None = None,
    ) -> None:
        self.repository = repository
        self.replay_auditor = replay_auditor or PaperLedgerReplayAuditor()

    async def replay_session(
        self,
        paper_session_id: str,
        *,
        now: datetime,
    ) -> PaperSessionReplayResult:
        if now.tzinfo is None or now.utcoffset() is None:
            raise PaperSessionReplayError(
                "PAPER_SESSION_REPLAY_TIME_NOT_TIMEZONE_AWARE"
            )
        stored = await self.repository.load_session(paper_session_id)
        reason_codes: list[str] = []
        replay_ledger_fingerprint = "0" * 64
        replay_pnl_fingerprint = "0" * 64
        replay_reconciliation_fingerprint = "0" * 64
        try:
            replayed_ledger = self.replay_auditor.replay_ledger(stored.ledger)
            replayed_pnl = PaperPnLEngine().calculate(
                ledger=replayed_ledger,
                now=stored.pnl.created_at,
                mark_prices=stored.pnl.mark_prices_krw,
            )
            replayed_reconciliation = PaperLedgerReconciliationEngine(
                replay_auditor=self.replay_auditor
            ).reconcile(
                ledger=replayed_ledger,
                pnl=replayed_pnl,
                now=stored.reconciliation.created_at,
            )
            replay_ledger_fingerprint = replayed_ledger.output_fingerprint
            replay_pnl_fingerprint = replayed_pnl.output_fingerprint
            replay_reconciliation_fingerprint = (
                replayed_reconciliation.output_fingerprint
            )
            if replay_ledger_fingerprint != stored.ledger.output_fingerprint:
                reason_codes.append("LEDGER_FINGERPRINT_MISMATCH")
            if replay_pnl_fingerprint != stored.pnl.output_fingerprint:
                reason_codes.append("PNL_FINGERPRINT_MISMATCH")
            if (
                replay_reconciliation_fingerprint
                != stored.reconciliation.output_fingerprint
            ):
                reason_codes.append("RECONCILIATION_FINGERPRINT_MISMATCH")
        except Exception:
            reason_codes.append("SESSION_REPLAY_BUILD_FAILED")

        reason_codes = sorted(set(reason_codes))
        status = (
            PaperSessionReplayStatus.PASS
            if not reason_codes
            else PaperSessionReplayStatus.FAIL
        )
        payload = {
            "paper_session_id": paper_session_id,
            "status": status,
            "source_ledger_fingerprint": stored.ledger.output_fingerprint,
            "replay_ledger_fingerprint": replay_ledger_fingerprint,
            "source_pnl_fingerprint": stored.pnl.output_fingerprint,
            "replay_pnl_fingerprint": replay_pnl_fingerprint,
            "source_reconciliation_fingerprint": (
                stored.reconciliation.output_fingerprint
            ),
            "replay_reconciliation_fingerprint": (
                replay_reconciliation_fingerprint
            ),
            "counts": stored.counts.model_dump(mode="json"),
            "reason_codes": reason_codes,
            "network_calls": 0,
            "oms_submit_attempted": False,
        }
        output_fingerprint = session_replay_fingerprint(payload)
        return PaperSessionReplayResult(
            replay_id="PSP-" + output_fingerprint[:24],
            replayed_at=now,
            output_fingerprint=output_fingerprint,
            **payload,
        )
