from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import pytest_asyncio
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.db.base import Base
import backend.db.models  # noqa: F401
from backend.ai.decision_bridge import validate_ai_decision_against_target
from backend.portfolio.fixture_loader import load_portfolio_state_fixture
from backend.portfolio.state_builder import PortfolioStateBuilder
from backend.tests.p5f_fixtures import p5f_target_snapshot, valid_bridge_decision
from backend.trading.candidate_order_preflight import (
    CandidateOrderRiskPreflightBuilder,
)
from backend.trading.candidate_order_preflight_models import (
    CandidateOrderPreflightMarketInput,
)
from backend.trading.trade_intent_builder import TradeIntentDeltaBuilder
from backend.paper_trading.ledger_engine import PaperLedgerEngine
from backend.paper_trading.ledger_models import PaperMarketSnapshot
from backend.paper_trading.pnl_engine import PaperPnLEngine
from backend.paper_trading.reconciliation_engine import (
    PaperLedgerReconciliationEngine,
)
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
)
from backend.paper_trading.session_replay import PaperSessionReplayService
from backend.paper_trading.report_engine import PaperDailyReportEngine
from backend.trading.paper_e2e_runner import run_paper_e2e_dry_run


P5G_PORTFOLIO_FIXTURES = (
    Path(__file__).resolve().parents[2] / "tests/fixtures/portfolio"
)
P5H_AS_OF = date(2026, 6, 22)
P5H_KST = ZoneInfo("Asia/Seoul")
P5H_FIXED_NOW = datetime(2026, 6, 22, 16, 30, tzinfo=P5H_KST)


@pytest.fixture
def build_trade_intent_context():
    def _build():
        target = p5f_target_snapshot()
        bridge_result = validate_ai_decision_against_target(
            valid_bridge_decision(target),
            target,
        )
        state = PortfolioStateBuilder().build(
            provider_result=load_portfolio_state_fixture(
                P5G_PORTFOLIO_FIXTURES / "portfolio_state_pass.json"
            ),
            as_of_date=P5H_AS_OF,
            now=P5H_FIXED_NOW,
        )
        snapshot = TradeIntentDeltaBuilder().build(
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            now=P5H_FIXED_NOW,
        )
        return target, bridge_result, state, snapshot

    return _build


@pytest.fixture
def build_trade_intent_snapshot(build_trade_intent_context):
    def _build():
        return build_trade_intent_context()[3]

    return _build


@pytest.fixture
def p5i_market_input():
    def _build(**overrides):
        payload = {
            "symbol": "005930",
            "close_price_krw": "71000",
            "avg_trading_value_20d_krw": "884000000000",
            "bid_ask_spread_pct": "0.001",
            "volatility_20d": "0.01",
            "market_regime": "risk_on",
        }
        payload.update(overrides)
        return CandidateOrderPreflightMarketInput.model_validate(payload)

    return _build


@pytest.fixture
def build_candidate_order_preflight_context(
    build_trade_intent_context,
    p5i_market_input,
):
    def _build(**overrides):
        target, bridge_result, state, trade_intent = build_trade_intent_context()
        builder = overrides.pop("builder", CandidateOrderRiskPreflightBuilder())
        snapshot = builder.build(
            trade_intent=trade_intent,
            target_snapshot=target,
            bridge_result=bridge_result,
            portfolio_state=state,
            market_input=overrides.pop("market_input", p5i_market_input()),
            trading_mode=overrides.pop("trading_mode", "dry_run"),
            now=P5H_FIXED_NOW,
            **overrides,
        )
        return target, bridge_result, state, trade_intent, snapshot

    return _build


@pytest.fixture
def p6a_now():
    return datetime(2026, 6, 22, 16, 31, tzinfo=P5H_KST)


@pytest.fixture
def p6a_result():
    return run_paper_e2e_dry_run()


@pytest.fixture
def p6a_market_factory(p6a_result, p6a_now):
    def _build(**overrides):
        payload = {
            "symbol": p6a_result.redacted_preflight.symbol,
            "as_of_date": p6a_result.manifest.as_of_date,
            "observed_at": p6a_now,
            "reference_price_krw": Decimal("71000"),
            "available_quantity": 1000,
        }
        payload.update(overrides)
        return PaperMarketSnapshot.model_validate(payload)

    return _build


@pytest.fixture
def p6a_engine_factory(p6a_result, p6a_now):
    def _build(**overrides):
        return PaperLedgerEngine(
            p5j_manifest=overrides.pop("p5j_manifest", p6a_result.manifest),
            starting_cash_krw=overrides.pop("starting_cash_krw", Decimal("100000000")),
            initial_positions=overrides.pop("initial_positions", None),
            created_at=overrides.pop("created_at", p6a_now),
            **overrides,
        )

    return _build


@pytest.fixture
def p6b_bundle(p6a_result, p6a_market_factory, p6a_engine_factory, p6a_now):
    market = p6a_market_factory()
    engine = p6a_engine_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=market,
        now=p6a_now,
    )
    engine.activate_order(order.paper_order_id, now=p6a_now)
    engine.fill_order(
        order.paper_order_id,
        market=market,
        now=p6a_now + timedelta(seconds=1),
        max_fill_quantity=10,
    )
    ledger = engine.snapshot()
    pnl = PaperPnLEngine().calculate(
        ledger=ledger,
        now=p6a_now + timedelta(seconds=2),
    )
    return {
        "p5j": p6a_result,
        "market": market,
        "engine": engine,
        "ledger": ledger,
        "pnl": pnl,
        "now": p6a_now + timedelta(seconds=3),
    }


@pytest.fixture
def p6c_bundle(p6b_bundle):
    reconciliation = PaperLedgerReconciliationEngine().reconcile(
        ledger=p6b_bundle["ledger"],
        pnl=p6b_bundle["pnl"],
        now=p6b_bundle["now"],
    )
    return {
        **p6b_bundle,
        "reconciliation": reconciliation,
        "persisted_at": p6b_bundle["now"] + timedelta(seconds=1),
        "replayed_at": p6b_bundle["now"] + timedelta(seconds=2),
    }


@pytest_asyncio.fixture
async def p6c_database(tmp_path):
    database_path = tmp_path / "p6c-paper-ledger.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path.as_posix()}"
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {
        "path": database_path,
        "engine": engine,
        "factory": factory,
    }
    await engine.dispose()


@pytest_asyncio.fixture
async def p6c_persisted(p6c_bundle, p6c_database):
    async with p6c_database["factory"]() as session:
        repository = PaperLedgerPersistenceRepository(session)
        receipt = await repository.persist_session(
            ledger=p6c_bundle["ledger"],
            pnl=p6c_bundle["pnl"],
            reconciliation=p6c_bundle["reconciliation"],
            now=p6c_bundle["persisted_at"],
        )
        await session.commit()
        replay = await PaperSessionReplayService(repository).replay_session(
            receipt.paper_session_id,
            now=p6c_bundle["replayed_at"],
        )
    return {
        **p6c_bundle,
        "receipt": receipt,
        "replay": replay,
        "database": p6c_database,
    }


@pytest_asyncio.fixture
async def p6d_report(p6c_persisted):
    generated_at = p6c_persisted["replayed_at"] + timedelta(seconds=1)
    async with p6c_persisted["database"]["factory"]() as session:
        repository = PaperLedgerPersistenceRepository(session)
        report = await PaperDailyReportEngine(repository).build_report(
            p6c_persisted["receipt"].paper_session_id,
            now=generated_at,
        )
    return {
        **p6c_persisted,
        "report": report,
        "generated_at": generated_at,
    }


@pytest_asyncio.fixture
async def p6i_database(tmp_path):
    database_path = tmp_path / "p6i-kis-virtual-evidence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p7c_database(tmp_path):
    database_path = tmp_path / "p7c-virtual-order-simulation.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p7e_database(tmp_path):
    database_path = tmp_path / "p7e-virtual-order-batch.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p7g_database(tmp_path):
    database_path = tmp_path / "p7g-batch-execution-paper-run.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p7h_database(tmp_path):
    database_path = tmp_path / "p7h-paper-run-promotion.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p7j_database(tmp_path):
    database_path = tmp_path / "p7j-multirun-readiness.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8b_database(tmp_path):
    database_path = tmp_path / "p8b-live-gate-design.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8d_database(tmp_path):
    database_path = tmp_path / "p8d-risk-policy-review.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8f_database(tmp_path):
    database_path = tmp_path / "p8f-pretrade-risk-review.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8i_database(tmp_path):
    database_path = tmp_path / "p8i-backtest-walkforward-review.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8l_database(tmp_path):
    database_path = tmp_path / "p8l-factor-scoring-adoption-review.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8m_database(tmp_path):
    database_path = tmp_path / "p8m-factor-engine-validation.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8o_database(tmp_path):
    database_path = tmp_path / "p8o-candidate-shadow-rollout-review.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8s_database(tmp_path):
    database_path = tmp_path / "p8s-candidate-canary-execution-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9j_database(tmp_path):
    database_path = tmp_path / "p9j-reset-transition-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9k_database(tmp_path):
    database_path = tmp_path / "p9k-reset-authorization-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9l_database(tmp_path):
    database_path = tmp_path / "p9l-new-rollout-readiness.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9o_database(tmp_path):
    database_path = tmp_path / "p9o-arm-dry-run-transition-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9p_database(tmp_path):
    database_path = tmp_path / "p9p-new-rollout-start-authorization-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9q_database(tmp_path):
    database_path = tmp_path / "p9q-shadow-activation-readiness.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9t_database(tmp_path):
    database_path = tmp_path / "p9t-activate-shadow-transition-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9u_database(tmp_path):
    database_path = tmp_path / "p9u-shadow-dual-write-capture-readiness.db"
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database_path.as_posix()}"
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9g_database(tmp_path):
    database_path = tmp_path / "p9g-confirm-authorization-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9f_database(tmp_path):
    database_path = tmp_path / "p9f-rollback-authorization-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9e_database(tmp_path):
    database_path = tmp_path / "p9e-confirm-transition-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p9b_database(tmp_path):
    database_path = tmp_path / "p9b-rollback-transition-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()


@pytest_asyncio.fixture
async def p8y_database(tmp_path):
    database_path = tmp_path / "p8y-candidate-daily-monitoring-persistence.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path.as_posix()}")

    @event.listens_for(engine.sync_engine, "connect")
    def _enable_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield {"path": database_path, "engine": engine, "factory": factory}
    await engine.dispose()
