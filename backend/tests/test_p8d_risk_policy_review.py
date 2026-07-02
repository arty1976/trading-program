from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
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
    ready_policy_window,
)


@pytest.mark.asyncio
async def test_missing_approved_and_rejected_review_states(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        assert (
            await repository.get_policy(evidence.risk_policy_id)
        ).policy_status is RiskPolicyPersistenceStatus.NOT_READY
        await repository.record_review(
            evidence.risk_policy_id,
            operator_name="alice",
            decision="APPROVED",
            reason="risk policy reviewed",
            now=P8D_NOW,
        )
        assert (
            await repository.get_policy(evidence.risk_policy_id)
        ).policy_status is RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE
        await repository.record_review(
            evidence.risk_policy_id,
            operator_name="bob",
            decision="REJECTED",
            reason="threshold concern",
            now=P8D_NOW,
        )
        assert (
            await repository.get_policy(evidence.risk_policy_id)
        ).policy_status is RiskPolicyPersistenceStatus.FAIL


@pytest.mark.asyncio
@pytest.mark.parametrize("factory", [not_ready_policy_evidence, failed_policy_evidence])
async def test_non_ready_policy_cannot_be_approved(p8d_database, factory):
    evidence = factory()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        with pytest.raises(
            VirtualRiskPolicyRepositoryError, match="NOT_APPROVAL_CANDIDATE"
        ):
            await repository.record_review(
                evidence.risk_policy_id,
                operator_name="alice",
                decision="APPROVED",
                reason="cannot approve incomplete policy",
                now=P8D_NOW,
            )


@pytest.mark.asyncio
async def test_revocation_overrides_approved_state_and_is_idempotent(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        await repository.record_review(
            evidence.risk_policy_id,
            operator_name="alice",
            decision="APPROVED",
            reason="reviewed",
            now=P8D_NOW,
        )
        first = await repository.record_revocation(
            evidence.risk_policy_id,
            operator_name="alice",
            reason="assumptions changed",
            now=P8D_NOW,
        )
        second = await repository.record_revocation(
            evidence.risk_policy_id,
            operator_name="alice",
            reason="assumptions changed",
            now=P8D_NOW,
        )
        stored = await repository.get_policy(evidence.risk_policy_id)
    assert first == second
    assert stored.policy_status is RiskPolicyPersistenceStatus.REVOKED


@pytest.mark.asyncio
async def test_non_approved_policy_cannot_be_revoked(p8d_database):
    evidence = ready_policy_evidence()
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(evidence, now=P8D_NOW)
        with pytest.raises(
            VirtualRiskPolicyRepositoryError, match="NOT_APPROVED_FOR_REVOCATION"
        ):
            await repository.record_revocation(
                evidence.risk_policy_id,
                operator_name="alice",
                reason="not yet approved",
                now=P8D_NOW,
            )


@pytest.mark.asyncio
async def test_supersession_blocks_old_and_new_requires_own_review(p8d_database):
    old = ready_policy_window("2026.07-old", 0, 30)
    new = ready_policy_window("2026.08-new", 40, 70)
    assert old.risk_policy_id != new.risk_policy_id
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await repository.record_policy(old, now=P8D_NOW)
        await repository.record_policy(new, now=P8D_NOW)
        await repository.record_review(
            old.risk_policy_id,
            operator_name="alice",
            decision="APPROVED",
            reason="old reviewed",
            now=P8D_NOW,
        )
        await repository.record_supersession(
            old.risk_policy_id,
            new.risk_policy_id,
            operator_name="alice",
            reason="new revision",
            now=P8D_NOW,
        )
        old_stored = await repository.get_policy(old.risk_policy_id)
        new_stored = await repository.get_policy(new.risk_policy_id)
    assert old_stored.policy_status is RiskPolicyPersistenceStatus.SUPERSEDED
    assert new_stored.policy_status is RiskPolicyPersistenceStatus.NOT_READY
    assert len(new_stored.supersedes) == 1
