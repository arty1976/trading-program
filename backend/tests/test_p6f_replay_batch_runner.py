from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select

from backend.db.models.paper import PaperSession
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatchRequest,
    PaperReplayDaySpec,
    PromotionStatus,
    ReplayDayScenario,
    ReplayDayStatus,
)
from backend.paper_trading.replay_batch_runner import (
    PaperReplayBatchRunner,
    _RebasedPaperE2ERunner,
)
from backend.trading.paper_e2e_models import PaperE2ERunRequest, PaperE2EStatus


KST = ZoneInfo("Asia/Seoul")


def _request(*days: PaperReplayDaySpec) -> PaperReplayBatchRequest:
    return PaperReplayBatchRequest(
        strategy_id="paper-e2e-v1",
        starting_cash_krw=Decimal("100000000"),
        days=list(days),
    )


def test_rebased_p5j_fixture_passes_on_non_original_date():
    target = date(2026, 6, 29)
    result = _RebasedPaperE2ERunner().run(
        PaperE2ERunRequest(
            as_of_date=target,
            now=datetime(2026, 6, 29, 16, 30, tzinfo=KST),
            strategy_id="paper-e2e-v1",
        )
    )
    assert result.manifest.status is PaperE2EStatus.PASS
    assert result.manifest.as_of_date == target
    assert sum(result.manifest.safety.external_network_calls.values()) == 0


@pytest.mark.asyncio
async def test_runner_executes_trade_no_trade_trade_batch(
    p6c_database,
    tmp_path,
):
    request = _request(
        PaperReplayDaySpec(session_date=date(2026, 6, 22)),
        PaperReplayDaySpec(
            session_date=date(2026, 6, 23),
            scenario=ReplayDayScenario.NO_TRADE,
        ),
        PaperReplayDaySpec(session_date=date(2026, 6, 24)),
    )
    async with p6c_database["factory"]() as session:
        batch = await PaperReplayBatchRunner(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        ).run(
            request,
            now=datetime(2026, 6, 24, 17, 0, tzinfo=KST),
        )
        await session.commit()
        session_count = await session.scalar(
            select(func.count()).select_from(PaperSession)
        )

    assert batch.status is PromotionStatus.PASS
    assert [item.status for item in batch.days] == [
        ReplayDayStatus.PASS,
        ReplayDayStatus.NO_TRADE,
        ReplayDayStatus.PASS,
    ]
    assert batch.metrics.trade_session_count == 2
    assert batch.metrics.no_trade_day_count == 1
    assert session_count == 2
    session_ids = [item.paper_session_id for item in batch.days if item.paper_session_id]
    assert len(session_ids) == len(set(session_ids)) == 2
    assert batch.network_calls == 0
    assert batch.oms_submit_attempted is False


@pytest.mark.asyncio
async def test_failure_day_blocks_all_downstream_days(p6c_database, tmp_path):
    request = _request(
        PaperReplayDaySpec(session_date=date(2026, 6, 22)),
        PaperReplayDaySpec(
            session_date=date(2026, 6, 23),
            scenario=ReplayDayScenario.FAILURE,
        ),
        PaperReplayDaySpec(session_date=date(2026, 6, 24)),
    )
    async with p6c_database["factory"]() as session:
        batch = await PaperReplayBatchRunner(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        ).run(
            request,
            now=datetime(2026, 6, 24, 17, 0, tzinfo=KST),
        )

    assert batch.status is PromotionStatus.FAIL
    assert [item.status for item in batch.days] == [
        ReplayDayStatus.PASS,
        ReplayDayStatus.FAIL,
        ReplayDayStatus.SKIPPED,
    ]
    assert "FAILURE_DAY_PRESENT" in batch.promotion.reason_codes
    assert "DOWNSTREAM_DAY_SKIPPED" in batch.promotion.reason_codes


@pytest.mark.asyncio
async def test_runner_rerun_reuses_durable_sessions(p6c_database, tmp_path):
    request = _request(
        PaperReplayDaySpec(session_date=date(2026, 6, 22)),
        PaperReplayDaySpec(session_date=date(2026, 6, 23)),
    )
    manifest_dir = tmp_path / "manifests"
    async with p6c_database["factory"]() as session:
        runner = PaperReplayBatchRunner(
            db_session=session,
            manifest_dir=manifest_dir,
        )
        first = await runner.run(
            request,
            now=datetime(2026, 6, 23, 17, 0, tzinfo=KST),
        )
        second = await runner.run(
            request,
            now=datetime(2026, 6, 23, 17, 0, tzinfo=KST),
        )
        session_count = await session.scalar(
            select(func.count()).select_from(PaperSession)
        )
    assert [item.paper_session_id for item in first.days] == [
        item.paper_session_id for item in second.days
    ]
    assert session_count == 2
    lines = (manifest_dir / "replay_batch_manifest.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lines) == 2
