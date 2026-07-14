"""P9P current-status judgment for a persisted P9M authorization."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationPersistenceStatus,
    NewRolloutStartAuthorizationSnapshot,
    is_new_rollout_start_authorization_granted,
)


def evaluate_new_rollout_start_authorization_status(
    evidence: NewRolloutStartAuthorizationEvidence,
    snapshot: NewRolloutStartAuthorizationSnapshot,
    *,
    now: datetime,
) -> NewRolloutStartAuthorizationPersistenceStatus:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    if not is_new_rollout_start_authorization_granted(evidence):
        return NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_NOT_GRANTED

    if snapshot.revoked_after_evidence:
        return NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_REVOKED

    if evidence.expires_at is not None and now > evidence.expires_at:
        return NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_EXPIRED

    return NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE
