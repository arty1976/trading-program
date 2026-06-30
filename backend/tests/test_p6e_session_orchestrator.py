"""Tests for P6E PaperTradingDayOrchestrator — full pipeline integration."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.db.base import Base
import backend.db.models  # noqa: F401

from backend.paper_trading.session_orchestrator import (
    PaperSessionOrchestratorError,
    PaperTradingDayOrchestrator,
)
from backend.paper_trading.session_orchestrator_contracts import (
    assert_day_session_manifest_pass,
)
from backend.paper_trading.session_orchestrator_models import (
    OrchestratorStageStatus,
    PaperDaySessionInput,
    PaperDaySessionPolicy,
)
from backend.paper_trading.ledger_models import PaperMarketSnapshot
from backend.trading.paper_e2e_runner import run_paper_e2e_dry_run

KST = ZoneInfo("Asia/Seoul")
_DATE = date(2026, 6, 22)
_NOW = datetime(2026, 6, 22, 16, 31, tzinfo=KST)


@pytest_asyncio.fixture
async def p6e_database(tmp_path):
    db_path = tmp_path / "p6e-test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _fk(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"engine": engine, "factory": factory}
    await engine.dispose()


@pytest.fixture(scope="module")
def dry_run_res():
    return run_paper_e2e_dry_run()


def _p5j_manifest(res):
    return res.manifest


def _market_snapshots(res):
    symbol = res.redacted_preflight.symbol
    return [
        PaperMarketSnapshot(
            symbol=symbol,
            as_of_date=_DATE,
            observed_at=_NOW,
            reference_price_krw=Decimal("71000"),
            available_quantity=1000,
        )
    ]


def _session_input(res, **overrides):
    base = dict(
        session_date=_DATE,
        strategy_id=res.redacted_preflight.strategy_id,
        starting_cash_krw=Decimal("100000000"),
        p5j_run_id=res.manifest.run_id,
    )
    base.update(overrides)
    return PaperDaySessionInput(**base)


def _order_intents(res):
    preflight = res.redacted_preflight
    return [
        {"symbol": preflight.symbol, "preflight": preflight},
    ]


@pytest.mark.asyncio
async def test_orchestrator_full_pipeline_pass(p6e_database, tmp_path, dry_run_res):
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        day_manifest = await orchestrator.run_day(
            session_input=_session_input(dry_run_res),
            p5j_manifest=_p5j_manifest(dry_run_res),
            market_snapshots=_market_snapshots(dry_run_res),
            order_intents=_order_intents(dry_run_res),
            now=_NOW,
        )
        await session.commit()

    assert day_manifest.status == "PASS"
    assert day_manifest.network_calls == 0
    assert day_manifest.oms_submit_attempted is False
    assert day_manifest.contains_broker_identifiers is False
    assert_day_session_manifest_pass(day_manifest)


@pytest.mark.asyncio
async def test_orchestrator_all_stages_present(p6e_database, tmp_path, dry_run_res):
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        day_manifest = await orchestrator.run_day(
            session_input=_session_input(dry_run_res),
            p5j_manifest=_p5j_manifest(dry_run_res),
            market_snapshots=_market_snapshots(dry_run_res),
            order_intents=_order_intents(dry_run_res),
            now=_NOW,
        )
        await session.commit()

    stage_names = {s.stage for s in day_manifest.stages}
    expected = {"P5J_DRY_RUN", "P6A_LEDGER_FILL", "P6B_RECONCILIATION", "P6C_PERSISTENCE", "P6D_REPORT"}
    assert expected == stage_names
    for stage in day_manifest.stages:
        assert stage.status is OrchestratorStageStatus.PASS


@pytest.mark.asyncio
async def test_orchestrator_p5j_fail_aborts_pipeline(p6e_database, tmp_path, dry_run_res):
    from unittest.mock import MagicMock
    bad_manifest = MagicMock()
    bad_manifest.status = "FAIL"
    bad_manifest.network_calls = 0
    bad_manifest.oms_submit_attempted = False

    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        with pytest.raises(PaperSessionOrchestratorError, match="P5J_DRY_RUN"):
            await orchestrator.run_day(
                session_input=_session_input(dry_run_res),
                p5j_manifest=bad_manifest,
                market_snapshots=_market_snapshots(dry_run_res),
                order_intents=_order_intents(dry_run_res),
                now=_NOW,
            )


@pytest.mark.asyncio
async def test_orchestrator_idempotent_rerun(p6e_database, tmp_path, dry_run_res):
    """Running the same session twice returns without error (idempotent persist)."""
    p5j = _p5j_manifest(dry_run_res)
    snapshots = _market_snapshots(dry_run_res)
    intents = _order_intents(dry_run_res)
    session_in = _session_input(dry_run_res)

    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        m1 = await orchestrator.run_day(
            session_input=session_in,
            p5j_manifest=p5j,
            market_snapshots=snapshots,
            order_intents=intents,
            now=_NOW,
        )
        await session.commit()

    async with p6e_database["factory"]() as session:
        orchestrator2 = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        m2 = await orchestrator2.run_day(
            session_input=session_in,
            p5j_manifest=p5j,
            market_snapshots=snapshots,
            order_intents=intents,
            now=_NOW,
        )
        await session.commit()

    # Both runs should produce valid PASS manifests
    assert m1.status == "PASS"
    assert m2.status == "PASS"
    assert m1.paper_session_id == m2.paper_session_id


@pytest.mark.asyncio
async def test_orchestrator_network_calls_zero(p6e_database, tmp_path, dry_run_res):
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        day_manifest = await orchestrator.run_day(
            session_input=_session_input(dry_run_res),
            p5j_manifest=_p5j_manifest(dry_run_res),
            market_snapshots=_market_snapshots(dry_run_res),
            order_intents=_order_intents(dry_run_res),
            now=_NOW,
        )
        await session.commit()

    assert day_manifest.network_calls == 0
    for stage in day_manifest.stages:
        assert stage.status is not OrchestratorStageStatus.FAIL


@pytest.mark.asyncio
async def test_orchestrator_naive_now_rejected(p6e_database, tmp_path, dry_run_res):
    naive_now = datetime(2026, 6, 22, 16, 31)
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        with pytest.raises(PaperSessionOrchestratorError, match="TIMEZONE"):
            await orchestrator.run_day(
                session_input=_session_input(dry_run_res),
                p5j_manifest=_p5j_manifest(dry_run_res),
                market_snapshots=_market_snapshots(dry_run_res),
                order_intents=_order_intents(dry_run_res),
                now=naive_now,
            )


@pytest.mark.asyncio
async def test_orchestrator_rejects_p5j_run_lineage_mismatch(
    p6e_database,
    tmp_path,
    dry_run_res,
):
    session_input = _session_input(dry_run_res, p5j_run_id="P5J-WRONG")
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        with pytest.raises(PaperSessionOrchestratorError, match="RUN_ID_MISMATCH"):
            await orchestrator.run_day(
                session_input=session_input,
                p5j_manifest=_p5j_manifest(dry_run_res),
                market_snapshots=_market_snapshots(dry_run_res),
                order_intents=_order_intents(dry_run_res),
                now=_NOW,
            )


@pytest.mark.asyncio
async def test_orchestrator_rejects_missing_market_snapshot(
    p6e_database,
    tmp_path,
    dry_run_res,
):
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        with pytest.raises(PaperSessionOrchestratorError, match="MARKET_SNAPSHOTS_EMPTY"):
            await orchestrator.run_day(
                session_input=_session_input(dry_run_res),
                p5j_manifest=_p5j_manifest(dry_run_res),
                market_snapshots=[],
                order_intents=_order_intents(dry_run_res),
                now=_NOW,
            )


@pytest.mark.asyncio
async def test_orchestrator_fill_failure_aborts_downstream(
    p6e_database,
    tmp_path,
    dry_run_res,
):
    async with p6e_database["factory"]() as session:
        orchestrator = PaperTradingDayOrchestrator(
            db_session=session,
            manifest_dir=tmp_path / "manifests",
        )
        with pytest.raises(PaperSessionOrchestratorError, match="P6A_LEDGER_FILL"):
            await orchestrator.run_day(
                session_input=_session_input(
                    dry_run_res,
                    starting_cash_krw=Decimal("1"),
                ),
                p5j_manifest=_p5j_manifest(dry_run_res),
                market_snapshots=_market_snapshots(dry_run_res),
                order_intents=_order_intents(dry_run_res),
                now=_NOW,
            )
