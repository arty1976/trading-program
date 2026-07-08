"""P9F status judgment for a persisted P8Z rollback authorization.

The persisted status answers a question the P8Z evidence alone cannot: *is this
authorization still good right now?* The evidence is a snapshot; the journal may
have grown since.

Resolution (fail-closed, first match wins):

1. the snapshot never granted the authorization -> ``AUTHORIZATION_NOT_GRANTED``
2. a post-evidence REJECT / WITHDRAW                -> ``AUTHORIZATION_REVOKED``
3. ``now`` past the approval TTL                    -> ``AUTHORIZATION_EXPIRED``
4. otherwise                                        -> ``AUTHORIZATION_ACTIVE``

Revocation outranks expiry: an operator's explicit withdrawal is the more
informative fact, and both are equally non-authorizing. Nothing here applies a P8U
transition, executes a rollback, or replaces the production P5C ranking.
"""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_persistence_models import (
    RollbackAuthorizationPersistenceStatus,
    RollbackAuthorizationSnapshot,
    is_authorization_granted,
)


def evaluate_rollback_authorization_status(
    evidence: RequestRollbackAuthorizationEvidence,
    snapshot: RollbackAuthorizationSnapshot,
    *,
    now: datetime,
) -> RollbackAuthorizationPersistenceStatus:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")

    if not is_authorization_granted(evidence):
        return RollbackAuthorizationPersistenceStatus.AUTHORIZATION_NOT_GRANTED

    if snapshot.revoked_after_evidence:
        return RollbackAuthorizationPersistenceStatus.AUTHORIZATION_REVOKED

    if evidence.expires_at is not None and now > evidence.expires_at:
        return RollbackAuthorizationPersistenceStatus.AUTHORIZATION_EXPIRED

    return RollbackAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE
