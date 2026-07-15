"""P9T fixtures: a real P9S ACTIVATE_SHADOW apply, ready to persist and audit.

The whole chain runs against one database (``p9t_database`` creates every table), so
P9Q/P9R/P9S sources are genuine rather than synthesized. Every timestamp is fixed and
timezone-aware and ``now`` is always injected -- no P9T helper reads the wall clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_activate_shadow_transition_applier import (
    apply_activate_shadow_transition,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    read_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.tests.p9r_fixtures import (
    DESIGNATED_OPERATOR,
    OPERATOR_DISPLAY_NAME,
    OTHER_OPERATOR,
    dispute_readiness,
    withdraw,
)
from backend.tests.p9s_fixtures import (
    APPLY_REASON,
    P9S_NOW,
    authorized_context_p9s,
)


P9T_NOW = P9S_NOW + timedelta(minutes=10)
P9T_AFTER_TTL = P9S_NOW + timedelta(days=2)

REVIEWER_PRINCIPAL = "op-shadow-owner"


class ShadowActivationTransitionContext:
    def __init__(self, *, s_ctx, evidence, transition, transition_lineage,
                 authorization_lineage) -> None:
        self.s_ctx = s_ctx
        self.evidence = evidence
        self.transition = transition
        self.transition_lineage = transition_lineage
        self.authorization_lineage = authorization_lineage

    @property
    def apply_id(self) -> str:
        return self.evidence.apply_id

    @property
    def source_gate(self):
        return self.s_ctx.source_gate

    @property
    def activation_journal(self):
        return self.s_ctx.activation_journal

    @property
    def authorization_journal(self):
        return self.s_ctx.authorization_journal

    def reload_lineages(self):
        self.transition_lineage = read_ranking_activation_journal(
            self.activation_journal
        )
        self.authorization_lineage = read_shadow_activation_authorization_journal(
            self.authorization_journal
        )


async def applied_context_p9t(session, tmp_path, *, now: datetime = P9S_NOW):
    """Run a genuine P9S apply, then hand back everything P9T needs to persist it."""
    s_ctx = await authorized_context_p9s(session, tmp_path, now=now)
    result = await apply_activate_shadow_transition(
        session,
        s_ctx.authorization,
        activation_journal_path=s_ctx.activation_journal,
        authorization_journal_path=s_ctx.authorization_journal,
        source_gate=s_ctx.source_gate,
        apply_operator_principal_id=DESIGNATED_OPERATOR,
        apply_operator_display_name=OPERATOR_DISPLAY_NAME,
        reason=APPLY_REASON,
        now=now,
    )
    return ShadowActivationTransitionContext(
        s_ctx=s_ctx,
        evidence=result.evidence,
        transition=result.transition,
        transition_lineage=read_ranking_activation_journal(s_ctx.activation_journal),
        authorization_lineage=read_shadow_activation_authorization_journal(
            s_ctx.authorization_journal
        ),
    )


async def blocked_context_p9t(session, tmp_path, *, now: datetime = P9S_NOW):
    """A P9S apply refused because a foreign principal attempted it."""
    s_ctx = await authorized_context_p9s(session, tmp_path, now=now)
    result = await apply_activate_shadow_transition(
        session,
        s_ctx.authorization,
        activation_journal_path=s_ctx.activation_journal,
        authorization_journal_path=s_ctx.authorization_journal,
        source_gate=s_ctx.source_gate,
        apply_operator_principal_id=OTHER_OPERATOR,
        reason=APPLY_REASON,
        now=now,
    )
    return ShadowActivationTransitionContext(
        s_ctx=s_ctx,
        evidence=result.evidence,
        transition=result.transition,
        transition_lineage=read_ranking_activation_journal(s_ctx.activation_journal),
        authorization_lineage=read_shadow_activation_authorization_journal(
            s_ctx.authorization_journal
        ),
    )


async def record_p9t(session, ctx, *, now: datetime = P9T_NOW):
    return await ShadowActivationTransitionRepository(
        session
    ).record_shadow_activation_transition_apply(
        ctx.evidence,
        transition_lineage=ctx.transition_lineage,
        authorization_lineage=ctx.authorization_lineage,
        source_gate=ctx.source_gate,
        now=now,
    )


async def get_p9t(session, ctx, *, now: datetime = P9T_NOW, live_lineage=None):
    return await ShadowActivationTransitionRepository(
        session
    ).get_shadow_activation_transition_apply(
        ctx.apply_id, now=now, live_activation_lineage=live_lineage
    )


def extend_live_lineage(ctx, actions, *, now: datetime = P9T_NOW):
    """Append legitimate descendants to a *copy* of the live chain (never the file)."""
    lineage = list(ctx.transition_lineage)
    previous = lineage[-1]
    for action in actions:
        co = (
            make_ranking_activation_operator_action(
                action,
                operator_name="risk-op",
                reason="co-sign",
                approved_at=now,
            )
            if action is RankingActivationAction.ACTIVATE_SHADOW
            else None
        )
        transition = build_ranking_activation_transition(
            action,
            now=now,
            operator_action=make_ranking_activation_operator_action(
                action,
                operator_name=OPERATOR_DISPLAY_NAME,
                reason="descendant",
                approved_at=now,
            ),
            co_operator_action=co,
            previous_transition=previous,
            p8t_gate=ctx.source_gate
            if action
            in (
                RankingActivationAction.ARM_DRY_RUN,
                RankingActivationAction.ACTIVATE_SHADOW,
            )
            else None,
        )
        lineage.append(transition)
        previous = transition
    return lineage


def withdraw_authorization_after_apply(ctx, *, now: datetime = P9T_NOW):
    withdraw(ctx.s_ctx.r_ctx, now=now, reason="revoke after apply")
    ctx.reload_lineages()


__all__ = [
    "DESIGNATED_OPERATOR",
    "OTHER_OPERATOR",
    "P9T_AFTER_TTL",
    "P9T_NOW",
    "REVIEWER_PRINCIPAL",
    "ShadowActivationTransitionContext",
    "applied_context_p9t",
    "blocked_context_p9t",
    "dispute_readiness",
    "extend_live_lineage",
    "get_p9t",
    "record_p9t",
    "withdraw_authorization_after_apply",
]
