"""P8D fail-closed effective-window active risk-policy resolution."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    ActiveRiskPolicyResolution,
    StoredRiskPolicy,
)
from backend.portfolio.kis_virtual_risk_policy_repository import (
    VirtualRiskPolicyRepository,
)


class VirtualRiskPolicyActiveError(RuntimeError):
    """Raised when active-policy resolution is ambiguous or fails closed."""


def _within_window(stored: StoredRiskPolicy, now: datetime) -> bool:
    policy = stored.evidence.policy
    if policy.effective_from is None or now < policy.effective_from:
        return False
    if policy.effective_until is not None and now >= policy.effective_until:
        return False
    return True


def _windows_overlap(left: StoredRiskPolicy, right: StoredRiskPolicy) -> bool:
    lp, rp = left.evidence.policy, right.evidence.policy
    if lp.effective_from is None or rp.effective_from is None:
        return True
    left_end = lp.effective_until
    right_end = rp.effective_until
    if left_end is not None and left_end <= rp.effective_from:
        return False
    if right_end is not None and right_end <= lp.effective_from:
        return False
    return True


async def resolve_active_risk_policy(
    repository: VirtualRiskPolicyRepository,
    *,
    now: datetime,
    policy_version: str | None = None,
) -> ActiveRiskPolicyResolution:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualRiskPolicyActiveError("P8D_TIME_NOT_AWARE")
    candidates = await repository.list_active_candidates()
    if policy_version is not None:
        candidates = [
            item
            for item in candidates
            if item.evidence.policy.policy_version == policy_version
        ]

    versions = [item.evidence.policy.policy_version for item in candidates]
    if len(versions) != len(set(versions)):
        raise VirtualRiskPolicyActiveError("P8D_DUPLICATE_ACTIVE_POLICY_VERSION")

    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            if _windows_overlap(candidates[i], candidates[j]):
                raise VirtualRiskPolicyActiveError("P8D_OVERLAPPING_ACTIVE_WINDOW")

    in_window = [item for item in candidates if _within_window(item, now)]
    if len(in_window) > 1:
        raise VirtualRiskPolicyActiveError("P8D_MULTIPLE_ACTIVE_POLICIES")
    if not in_window:
        return ActiveRiskPolicyResolution(
            resolved=False,
            as_of=now,
            reason="P8D_NO_ACTIVE_POLICY",
        )
    active = in_window[0]
    policy = active.evidence.policy
    return ActiveRiskPolicyResolution(
        resolved=True,
        as_of=now,
        reason="P8D_ACTIVE_POLICY_RESOLVED",
        policy_id=active.evidence.risk_policy_id,
        policy_version=policy.policy_version,
        effective_from=policy.effective_from,
        effective_until=policy.effective_until,
        order_submission_allowed=False,
    )
