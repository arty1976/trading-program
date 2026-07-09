"""P9I fixtures: a real P9H RESET_AUTHORIZED source ready for P8U RESET."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationStatus,
)
from backend.tests.p9h_fixtures import (
    P9H_NOW,
    authorize,
    live_activation_state,
    persist_closed,
    reset_context,
)


P9I_NOW = datetime(2026, 7, 8, 19, 0, tzinfo=P9H_NOW.tzinfo)
P9I_AFTER_TTL = P9H_NOW + timedelta(hours=26)


class ResetApplyContext:
    def __init__(self, *, ctx, authorization):
        self.ctx = ctx
        self.authorization = authorization

    @property
    def activation_journal(self) -> Path:
        return self.ctx.activation_journal

    @property
    def authorization_journal(self) -> Path:
        return self.ctx.journal_path

    @property
    def close_apply_id(self) -> str:
        return self.ctx.close_apply_id


async def authorized_reset_apply_context(session, tmp_path) -> ResetApplyContext:
    """A persisted P9E closed chain plus P9H RESET_AUTHORIZED evidence."""
    ctx = await reset_context(session, tmp_path)
    await persist_closed(session, ctx)
    authorize(ctx, now=P9H_NOW)
    authorization = evaluate_reset_authorization(
        ctx.close_evidence,
        chain_close_verified=True,
        journal_state=replay_reset_authorization_journal(ctx.journal_path),
        activation_state=live_activation_state(ctx),
        now=P9I_NOW,
    )
    assert authorization.status is ResetAuthorizationStatus.RESET_AUTHORIZED
    return ResetApplyContext(ctx=ctx, authorization=authorization)


def activation_transition_count(path: Path) -> int:
    return len(read_ranking_activation_journal(path))


def current_activation_state(path: Path):
    return replay_ranking_activation_journal(path)


__all__ = [
    "P9I_NOW",
    "P9I_AFTER_TTL",
    "ResetApplyContext",
    "authorized_reset_apply_context",
    "activation_transition_count",
    "current_activation_state",
]
