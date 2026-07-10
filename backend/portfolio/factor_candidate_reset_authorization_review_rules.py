"""P9K status judgment for a persisted RESET authorization.

The P9H evidence is a snapshot; the RSAA journal may have grown since. P9K answers
whether the authorization is still usable now without applying RESET or replacing
rankings.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_reset_authorization_persistence_models import (
    ResetAuthorizationPersistenceStatus,
    ResetAuthorizationSnapshot,
    is_reset_authorization_granted,
)


def evaluate_reset_authorization_status(
    evidence: ResetAuthorizationEvidence,
    snapshot: ResetAuthorizationSnapshot,
    *,
    now: datetime,
) -> ResetAuthorizationPersistenceStatus:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    if not is_reset_authorization_granted(evidence):
        return ResetAuthorizationPersistenceStatus.AUTHORIZATION_NOT_GRANTED

    if snapshot.revoked_after_evidence:
        return ResetAuthorizationPersistenceStatus.AUTHORIZATION_REVOKED

    if evidence.expires_at is not None and now > evidence.expires_at:
        return ResetAuthorizationPersistenceStatus.AUTHORIZATION_EXPIRED

    return ResetAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE
