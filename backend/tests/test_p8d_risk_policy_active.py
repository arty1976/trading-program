from __future__ import annotations

import pytest

from backend.portfolio.kis_virtual_risk_policy_active import (
    VirtualRiskPolicyActiveError,
    resolve_active_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)
from backend.tests.p8d_fixtures import P8D_NOW, ready_policy_window


async def _record_and_approve(repository, evidence):
    await repository.record_policy(evidence, now=P8D_NOW)
    await repository.record_review(
        evidence.risk_policy_id,
        operator_name="alice",
        decision="APPROVED",
        reason="approved for activation",
        now=P8D_NOW,
    )


@pytest.mark.asyncio
async def test_resolves_single_in_window_policy_and_excludes_future(p8d_database):
    current = ready_policy_window("2026.07-current", 0, 30)
    future = ready_policy_window("2026.09-future", 40, 70)
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await _record_and_approve(repository, current)
        await _record_and_approve(repository, future)
        resolution = await resolve_active_risk_policy(repository, now=P8D_NOW)
    assert resolution.resolved is True
    assert resolution.policy_id == current.risk_policy_id
    assert resolution.order_submission_allowed is False


@pytest.mark.asyncio
async def test_policy_outside_effective_window_is_not_active(p8d_database):
    future = ready_policy_window("2026.09-future", 40, 70)
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await _record_and_approve(repository, future)
        resolution = await resolve_active_risk_policy(repository, now=P8D_NOW)
    assert resolution.resolved is False
    assert resolution.reason == "P8D_NO_ACTIVE_POLICY"


@pytest.mark.asyncio
async def test_overlapping_active_windows_fail_closed(p8d_database):
    first = ready_policy_window("2026.07-a", 0, 60)
    second = ready_policy_window("2026.07-b", 30, 90)
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await _record_and_approve(repository, first)
        await _record_and_approve(repository, second)
        with pytest.raises(
            VirtualRiskPolicyActiveError, match="OVERLAPPING_ACTIVE_WINDOW"
        ):
            await resolve_active_risk_policy(repository, now=P8D_NOW)


@pytest.mark.asyncio
async def test_duplicate_active_policy_version_fail_closed(p8d_database):
    first = ready_policy_window("2026.07-dup", 0, 30)
    second = ready_policy_window("2026.07-dup", 40, 70)
    assert first.risk_policy_id != second.risk_policy_id
    async with p8d_database["factory"]() as session:
        repository = VirtualRiskPolicyRepository(session)
        await _record_and_approve(repository, first)
        await _record_and_approve(repository, second)
        with pytest.raises(
            VirtualRiskPolicyActiveError, match="DUPLICATE_ACTIVE_POLICY_VERSION"
        ):
            await resolve_active_risk_policy(repository, now=P8D_NOW)
