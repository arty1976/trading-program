"""P9H fixtures: a real cleanly-closed rollback chain plus RESET journal helpers.

The whole chain upstream is genuine: P8U driven to ROLLED_BACK by a real P9D
apply, persisted by P9E as ROLLBACK_CHAIN_CLOSED. P9H reads that close evidence
(``CTAE``) and the live P8U journal head (the P9D CONFIRM_ROLLBACK ``CRAT``).

The upstream P9B/P9E repositories live in ``p9b_database`` / ``p9e_database``; the
gate itself is pure, so most tests only need the CTAE evidence and the P8U journal.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    ResetAuthorizationPolicy,
    build_reset_authorization_action,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    append_reset_authorization_action,
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationAction,
)
from backend.tests.p9e_fixtures import (
    P9E_NOW,
    closed_context,
    record_apply,
)


P9H_NOW = datetime(2026, 7, 8, 17, 0, tzinfo=P9E_NOW.tzinfo)
P9H_AFTER_TTL = P9H_NOW + timedelta(hours=25)


class ResetContext:
    def __init__(self, *, closed, journal_path: Path):
        self.closed = closed
        self.journal_path = journal_path

    @property
    def close_evidence(self):
        return self.closed.evidence

    @property
    def activation_journal(self) -> Path:
        return self.closed.ctx.activation_journal

    @property
    def close_apply_id(self) -> str:
        return self.closed.evidence.apply_id


async def reset_context(upstream_session, tmp_path, *, operator: str = "alice") -> ResetContext:
    """A genuinely closed rollback chain, ready for RESET authorization."""
    closed = await closed_context(upstream_session, tmp_path, operator=operator)
    return ResetContext(closed=closed, journal_path=tmp_path / "reset-authorization.jsonl")


def live_activation_state(ctx: ResetContext) -> RankingActivationJournalState:
    return replay_ranking_activation_journal(ctx.activation_journal)


def matching_activation_state(close_evidence) -> RankingActivationJournalState:
    """The live P8U head the close evidence was produced against (ROLLED_BACK)."""
    return RankingActivationJournalState(
        current_state=RankingRolloutActivationState.ROLLED_BACK,
        output_mode=RankingRolloutOutputMode.NONE,
        transition_count=4,
        last_transition_id=close_evidence.applied_transition_id,
        source_gate_id=close_evidence.source_gate_id,
        adoption_id=close_evidence.adoption_id,
    )


def stale_transition_activation_state(close_evidence):
    return matching_activation_state(close_evidence).model_copy(
        update={"last_transition_id": "CRAT-" + "0" * 24}
    )


def stale_adoption_activation_state(close_evidence):
    return matching_activation_state(close_evidence).model_copy(
        update={"adoption_id": "FSA-" + "0" * 24}
    )


def stale_gate_activation_state(close_evidence):
    return matching_activation_state(close_evidence).model_copy(
        update={"source_gate_id": "CRRG-" + "0" * 24}
    )


def not_rolled_back_activation_state(close_evidence):
    """The journal is still SHADOW_ACTIVE: RESET is not legal there."""
    return matching_activation_state(close_evidence).model_copy(
        update={
            "current_state": RankingRolloutActivationState.SHADOW_ACTIVE,
            "output_mode": RankingRolloutOutputMode.DUAL_WRITE_SHADOW,
        }
    )


def wrong_output_mode_activation_state(close_evidence):
    return matching_activation_state(close_evidence).model_copy(
        update={"output_mode": RankingRolloutOutputMode.LEGACY_ONLY}
    )


def record_action(
    ctx: ResetContext,
    action: ResetAuthorizationAction | str,
    *,
    operator_name: str,
    reason: str = "reviewed",
    now: datetime = P9H_NOW,
    policy: ResetAuthorizationPolicy | None = None,
):
    state = replay_reset_authorization_journal(ctx.journal_path)
    evidence = build_reset_authorization_action(
        ctx.close_evidence,
        ResetAuthorizationAction(action),
        now=now,
        operator_name=operator_name,
        reason=reason,
        journal_state=state,
        policy=policy,
    )
    append_reset_authorization_action(ctx.journal_path, evidence)
    return evidence


def authorize(
    ctx: ResetContext,
    *,
    now: datetime = P9H_NOW,
    policy: ResetAuthorizationPolicy | None = None,
):
    """Two distinct operators approve, reaching the AUTHORIZED lifecycle."""
    record_action(ctx, "APPROVE", operator_name="alice", now=now, policy=policy)
    record_action(
        ctx, "APPROVE", operator_name="bob", now=now + timedelta(hours=1), policy=policy
    )
    return replay_reset_authorization_journal(ctx.journal_path)


# ---------------------------------------------------------------------------
# P9E DB helpers (for the CLI + close-status blocking tests)
# ---------------------------------------------------------------------------

async def persist_closed(session, ctx: ResetContext):
    """Persist the closed chain into a P9E database and return its apply id."""
    await record_apply(session, ctx.closed)
    await session.commit()
    return ctx.close_apply_id


async def persist_disputed(session, ctx: ResetContext):
    """Persist, then record a P9E DISPUTE so the close becomes CLOSE_DISPUTED."""
    await record_apply(session, ctx.closed)
    await submit_confirm_transition_review(
        session,
        ctx.close_apply_id,
        operator_name="carol",
        decision="DISPUTE",
        reason="the close was wrong",
        now=P9E_NOW,
    )
    await session.commit()
    return ctx.close_apply_id


__all__ = [
    "P9H_NOW",
    "P9H_AFTER_TTL",
    "ResetContext",
    "reset_context",
    "live_activation_state",
    "matching_activation_state",
    "stale_transition_activation_state",
    "stale_adoption_activation_state",
    "stale_gate_activation_state",
    "not_rolled_back_activation_state",
    "wrong_output_mode_activation_state",
    "record_action",
    "authorize",
    "persist_closed",
    "persist_disputed",
]
