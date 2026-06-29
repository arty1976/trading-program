from __future__ import annotations

import pytest

from backend.paper_trading.persistence_models import PaperSessionReplayStatus
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
    PaperPersistenceRepositoryError,
)
from backend.paper_trading.report_contracts import PaperReportContractError
from backend.paper_trading.report_engine import (
    PaperDailyReportEngine,
    PaperReportEngineError,
)


@pytest.mark.asyncio
async def test_report_engine_builds_daily_report_from_persisted_session(p6d_report):
    report = p6d_report["report"]
    assert report.paper_session_id == p6d_report["receipt"].paper_session_id
    assert report.as_of_date == p6d_report["ledger"].as_of_date
    assert report.reconciliation_status == "PASS"
    assert report.ledger_output_fingerprint == p6d_report["ledger"].output_fingerprint
    assert report.network_calls == 0
    assert report.oms_submit_attempted is False


@pytest.mark.asyncio
async def test_report_engine_blocks_failed_session_replay(p6c_persisted):
    failed = p6c_persisted["replay"].model_construct(
        **{
            **p6c_persisted["replay"].__dict__,
            "status": PaperSessionReplayStatus.FAIL,
            "reason_codes": ["REPLAY_FINGERPRINT_MISMATCH"],
        }
    )

    class FailedReplayService:
        async def replay_session(self, _paper_session_id, *, now):
            return failed

    async with p6c_persisted["database"]["factory"]() as session:
        repository = PaperLedgerPersistenceRepository(session)
        with pytest.raises(PaperReportContractError, match="INPUT_INVALID"):
            await PaperDailyReportEngine(
                repository,
                replay_service=FailedReplayService(),
            ).build_report(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"],
            )


@pytest.mark.asyncio
async def test_report_engine_blocks_missing_session(p6c_database, p6c_bundle):
    async with p6c_database["factory"]() as session:
        with pytest.raises(PaperPersistenceRepositoryError, match="NOT_FOUND"):
            await PaperDailyReportEngine(
                PaperLedgerPersistenceRepository(session)
            ).build_report(
                "PS-" + "0" * 24,
                now=p6c_bundle["replayed_at"],
            )


@pytest.mark.asyncio
async def test_report_engine_requires_timezone_aware_time(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        with pytest.raises(PaperReportEngineError, match="TIME_NOT_TIMEZONE_AWARE"):
            await PaperDailyReportEngine(
                PaperLedgerPersistenceRepository(session)
            ).build_report(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"].replace(tzinfo=None),
            )
