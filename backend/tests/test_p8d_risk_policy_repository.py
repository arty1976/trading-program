from __future__ import annotations

import pytest
from sqlalchemy import select, update

from backend.db.models.kis_virtual_risk_policy import (
    KisVirtualRiskPolicyCheckRecord,
    KisVirtualRiskPolicyRecord,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
    VirtualRiskPolicyRepositoryError,
)
from backend.tests.p8d_fixtures import (
    P8D_NOW,
    failed_policy_evidence,
    not_ready_policy_evidence,
    ready_policy_evidence,
)


@pytest.mark.asyncio
async def test_record_and_replay_policy(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        receipt = await repository.record_policy(evidence, now=P8D_NOW)
        await session.commit()
        stored = await repository.get_policy(evidence.risk_policy_id)
    assert receipt.stored is True
    assert stored.evidence.output_fingerprint == evidence.output_fingerprint
    assert len(stored.checks) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "factory", [ready_policy_evidence, not_ready_policy_evidence, failed_policy_evidence]
)
async def test_all_source_statuses_are_storable(p8d_database, factory):
    evidence = factory()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        stored = await repository.get_policy(evidence.risk_policy_id)
    assert stored is not None
    assert stored.evidence.order_submission_allowed is False


@pytest.mark.asyncio
async def test_same_policy_and_fingerprint_is_idempotent(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await session.commit()
        receipt = await repository.record_policy(evidence, now=P8D_NOW)
    assert receipt.idempotent is True
    assert receipt.stored is False


@pytest.mark.asyncio
async def test_same_policy_id_different_fingerprint_fails(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await session.commit()
        await session.execute(
            update(KisVirtualRiskPolicyRecord).values(output_fingerprint="f" * 64)
        )
        await session.commit()
        with pytest.raises(
            VirtualRiskPolicyRepositoryError, match="FINGERPRINT_CONFLICT"
        ):
            await repository.record_policy(evidence, now=P8D_NOW)


@pytest.mark.asyncio
async def test_check_row_tamper_fails_replay(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualRiskPolicyCheckRecord))
        row.enabled = not row.enabled
        await session.commit()
        with pytest.raises(
            VirtualRiskPolicyRepositoryError, match="REPLAY_MISMATCH"
        ):
            await repository.get_policy(evidence.risk_policy_id)


@pytest.mark.asyncio
async def test_threshold_tamper_fails_replay(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await session.commit()
        row = await session.scalar(select(KisVirtualRiskPolicyRecord))
        row.max_order_notional_krw = "999"
        await session.commit()
        with pytest.raises(
            VirtualRiskPolicyRepositoryError, match="REPLAY_MISMATCH"
        ):
            await repository.get_policy(evidence.risk_policy_id)
