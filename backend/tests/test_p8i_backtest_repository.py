from __future__ import annotations

import pytest
from sqlalchemy import select

from backend.backtest.persistence_repository import (
    BacktestPersistenceRepositoryError,
    BacktestResultRepository,
)
from backend.db.models.kis_backtest import KisBacktestResultRecord
from backend.tests.p8i_fixtures import P8I_NOW, backtest_result


@pytest.mark.asyncio
async def test_record_and_replay_result(p8i_database):
    result = backtest_result()
    async with p8i_database["factory"]() as session:
        repository = BacktestResultRepository(session)
        receipt = await repository.record_result(result, now=P8I_NOW)
        await session.commit()
        stored = await repository.get_result(result.output_fingerprint)
    assert receipt.stored is True
    assert receipt.result_id == result.output_fingerprint
    assert stored.result == result
    assert stored.result.order_submission_allowed is False


@pytest.mark.asyncio
async def test_record_result_is_idempotent(p8i_database):
    result = backtest_result()
    async with p8i_database["factory"]() as session:
        repository = BacktestResultRepository(session)
        await repository.record_result(result, now=P8I_NOW)
        await session.commit()
        receipt = await repository.record_result(result, now=P8I_NOW)
    assert receipt.idempotent is True
    assert receipt.stored is False


@pytest.mark.asyncio
async def test_result_column_tamper_fails_replay(p8i_database):
    result = backtest_result()
    async with p8i_database["factory"]() as session:
        repository = BacktestResultRepository(session)
        await repository.record_result(result, now=P8I_NOW)
        await session.commit()
        row = await session.scalar(select(KisBacktestResultRecord))
        row.sharpe = "999"
        await session.commit()
        with pytest.raises(
            BacktestPersistenceRepositoryError, match="BACKTEST_REPLAY_MISMATCH"
        ):
            await repository.get_result(result.output_fingerprint)
