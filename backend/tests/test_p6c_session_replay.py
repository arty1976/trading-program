from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from backend.db.models.paper import PaperCashLedgerEntry, SimulatedFillRecord
from backend.paper_trading.persistence_contracts import assert_session_replay_pass
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
    PaperPersistenceRepositoryError,
)
from backend.paper_trading.session_replay import (
    PaperSessionReplayError,
    PaperSessionReplayService,
)


@pytest.mark.asyncio
async def test_session_replay_matches_all_original_fingerprints(p6c_persisted):
    replay = p6c_persisted["replay"]
    assert_session_replay_pass(replay)
    assert replay.source_ledger_fingerprint == replay.replay_ledger_fingerprint
    assert replay.source_pnl_fingerprint == replay.replay_pnl_fingerprint
    assert (
        replay.source_reconciliation_fingerprint
        == replay.replay_reconciliation_fingerprint
    )
    assert replay.network_calls == 0
    assert replay.oms_submit_attempted is False


@pytest.mark.asyncio
async def test_session_replay_survives_engine_restart(p6c_persisted):
    database = p6c_persisted["database"]
    await database["engine"].dispose()
    restarted_engine = create_async_engine(
        f"sqlite+aiosqlite:///{database['path'].as_posix()}"
    )
    restarted_factory = async_sessionmaker(restarted_engine, expire_on_commit=False)
    try:
        async with restarted_factory() as session:
            replay = await PaperSessionReplayService(
                PaperLedgerPersistenceRepository(session)
            ).replay_session(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"] + timedelta(seconds=1),
            )
        assert_session_replay_pass(replay)
    finally:
        await restarted_engine.dispose()


@pytest.mark.asyncio
async def test_tampered_fill_payload_blocks_replay(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        row = await session.scalar(select(SimulatedFillRecord))
        payload = dict(row.fill_payload)
        payload["quantity"] += 1
        row.fill_payload = payload
        await session.commit()
    async with p6c_persisted["database"]["factory"]() as session:
        with pytest.raises(
            PaperPersistenceRepositoryError,
            match="SIMULATED_FILL",
        ):
            await PaperSessionReplayService(
                PaperLedgerPersistenceRepository(session)
            ).replay_session(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"],
            )


@pytest.mark.asyncio
async def test_cash_ledger_mismatch_blocks_replay(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        row = await session.scalar(
            select(PaperCashLedgerEntry).where(
                PaperCashLedgerEntry.event_sequence == 0
            )
        )
        row.balance_krw += 1
        await session.commit()
    async with p6c_persisted["database"]["factory"]() as session:
        with pytest.raises(PaperPersistenceRepositoryError, match="CASH_ROW"):
            await PaperSessionReplayService(
                PaperLedgerPersistenceRepository(session)
            ).replay_session(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"],
            )


@pytest.mark.asyncio
async def test_replay_time_must_be_timezone_aware(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        with pytest.raises(PaperSessionReplayError, match="TIME_NOT_TIMEZONE_AWARE"):
            await PaperSessionReplayService(
                PaperLedgerPersistenceRepository(session)
            ).replay_session(
                p6c_persisted["receipt"].paper_session_id,
                now=p6c_persisted["replayed_at"].replace(tzinfo=None),
            )
