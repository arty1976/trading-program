from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_virtual_live_gate_design import (
    KisVirtualLiveGateDesignRecord,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
    VirtualLiveGateDesignRepositoryError,
)
from backend.tests.p7i_fixtures import P7I_NOW
from backend.tests.p8b_fixtures import ready_design


@pytest.mark.asyncio
async def test_record_and_replay_design(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        receipt = await repository.record_design(evidence, now=P7I_NOW)
        await session.commit()
        stored = await repository.get_design(evidence.design_id)
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert len(stored.contract_fingerprints) == 8


@pytest.mark.asyncio
async def test_same_design_and_fingerprint_is_idempotent(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        await session.commit()
        receipt = await repository.record_design(evidence, now=P7I_NOW)
    assert receipt.idempotent is True
    assert receipt.stored is False


@pytest.mark.asyncio
async def test_same_design_id_different_fingerprint_fails(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        await session.commit()
        await session.execute(
            update(KisVirtualLiveGateDesignRecord).values(
                output_fingerprint="f" * 64
            )
        )
        await session.commit()
        with pytest.raises(
            VirtualLiveGateDesignRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await repository.record_design(evidence, now=P7I_NOW)


@pytest.mark.asyncio
async def test_contract_fingerprint_tamper_fails_replay(p8b_database):
    evidence = ready_design()
    async with p8b_database["factory"]() as session:
        repository = VirtualLiveGateDesignRepository(session)
        await repository.record_design(evidence, now=P7I_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualLiveGateDesignRecord))
        row.risk_policy_contract_fingerprint = "f" * 64
        await session.commit()
        with pytest.raises(
            VirtualLiveGateDesignRepositoryError, match="REPLAY_MISMATCH"
        ):
            await repository.get_design(evidence.design_id)
