from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import func, select

from backend.db.models.paper import (
    PaperCashLedgerEntry,
    PaperOrderRecord,
    PaperPositionLedgerEntry,
    PaperReconciliationRun,
    PaperSession,
    SimulatedFillRecord,
)
from backend.paper_trading.persistence_contracts import PaperPersistenceContractError
from backend.paper_trading.persistence_repository import (
    PaperLedgerPersistenceRepository,
    PaperPersistenceRepositoryError,
)


@pytest.mark.asyncio
async def test_persist_session_writes_all_six_tables(p6c_bundle, p6c_database):
    async with p6c_database["factory"]() as session:
        repository = PaperLedgerPersistenceRepository(session)
        receipt = await repository.persist_session(
            ledger=p6c_bundle["ledger"],
            pnl=p6c_bundle["pnl"],
            reconciliation=p6c_bundle["reconciliation"],
            now=p6c_bundle["persisted_at"],
        )
        await session.commit()
        models = (
            PaperSession,
            PaperOrderRecord,
            SimulatedFillRecord,
            PaperCashLedgerEntry,
            PaperPositionLedgerEntry,
            PaperReconciliationRun,
        )
        counts = [
            await session.scalar(select(func.count()).select_from(model))
            for model in models
        ]

    assert receipt.idempotent is False
    assert receipt.network_calls == 0
    assert receipt.oms_submit_attempted is False
    assert counts == [
        1,
        len(p6c_bundle["ledger"].orders),
        len(p6c_bundle["ledger"].fills),
        1 + len(p6c_bundle["ledger"].fills),
        len(p6c_bundle["ledger"].opening_positions)
        + len(p6c_bundle["ledger"].positions),
        1,
    ]


@pytest.mark.asyncio
async def test_persist_session_is_idempotent(p6c_bundle, p6c_database):
    async with p6c_database["factory"]() as session:
        repository = PaperLedgerPersistenceRepository(session)
        first = await repository.persist_session(
            ledger=p6c_bundle["ledger"],
            pnl=p6c_bundle["pnl"],
            reconciliation=p6c_bundle["reconciliation"],
            now=p6c_bundle["persisted_at"],
        )
        await session.commit()
        second = await repository.persist_session(
            ledger=p6c_bundle["ledger"],
            pnl=p6c_bundle["pnl"],
            reconciliation=p6c_bundle["reconciliation"],
            now=p6c_bundle["persisted_at"] + timedelta(seconds=1),
        )
        await session.commit()
        session_count = await session.scalar(
            select(func.count()).select_from(PaperSession)
        )
        fill_count = await session.scalar(
            select(func.count()).select_from(SimulatedFillRecord)
        )

    assert first.paper_session_id == second.paper_session_id
    assert first.idempotent is False
    assert second.idempotent is True
    assert session_count == 1
    assert fill_count == len(p6c_bundle["ledger"].fills)


@pytest.mark.asyncio
async def test_load_session_reconstructs_original_models(p6c_persisted):
    async with p6c_persisted["database"]["factory"]() as session:
        stored = await PaperLedgerPersistenceRepository(session).load_session(
            p6c_persisted["receipt"].paper_session_id
        )
    assert stored.ledger == p6c_persisted["ledger"]
    assert stored.pnl == p6c_persisted["pnl"]
    assert stored.reconciliation == p6c_persisted["reconciliation"]


@pytest.mark.asyncio
async def test_duplicate_fill_input_is_blocked(p6c_bundle, p6c_database):
    forged = p6c_bundle["ledger"].model_construct(
        **{
            **p6c_bundle["ledger"].__dict__,
            "fills": [
                p6c_bundle["ledger"].fills[0],
                p6c_bundle["ledger"].fills[0],
            ],
        }
    )
    async with p6c_database["factory"]() as session:
        with pytest.raises(PaperPersistenceContractError):
            await PaperLedgerPersistenceRepository(session).persist_session(
                ledger=forged,
                pnl=p6c_bundle["pnl"],
                reconciliation=p6c_bundle["reconciliation"],
                now=p6c_bundle["persisted_at"],
            )


@pytest.mark.asyncio
async def test_missing_session_fails_closed(p6c_database):
    async with p6c_database["factory"]() as session:
        with pytest.raises(PaperPersistenceRepositoryError, match="NOT_FOUND"):
            await PaperLedgerPersistenceRepository(session).load_session(
                "PS-" + "0" * 24
            )


@pytest.mark.asyncio
async def test_persist_time_must_be_timezone_aware(p6c_bundle, p6c_database):
    async with p6c_database["factory"]() as session:
        with pytest.raises(
            PaperPersistenceRepositoryError,
            match="TIME_NOT_TIMEZONE_AWARE",
        ):
            await PaperLedgerPersistenceRepository(session).persist_session(
                ledger=p6c_bundle["ledger"],
                pnl=p6c_bundle["pnl"],
                reconciliation=p6c_bundle["reconciliation"],
                now=p6c_bundle["persisted_at"].replace(tzinfo=None),
            )
