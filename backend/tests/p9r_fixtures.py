"""P9R fixtures: a clean P9Q candidate plus a single-operator SHAA journal.

Every timestamp here is fixed and timezone-aware; ``now`` is always injected. No
P9R helper reads the wall clock for INITIATE, the cooldown boundary, CONFIRM, TTL
expiry, WITHDRAW, or status evaluation.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    make_shadow_activation_authorization_action,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    append_shadow_activation_authorization_action,
    replay_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_models import (
    DEFAULT_AUTHORIZATION_TTL_SECONDS,
    DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS,
    ShadowActivationAuthorizationActionType,
    ShadowActivationAuthorizationPolicy,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessReviewDecision,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)
from backend.tests.p8u_fixtures import operator
from backend.tests.p9q_fixtures import (
    P9Q_NOW,
    blocked_p9o_context_p9q,
    clean_context_p9q,
    later_p9l_dispute_context_p9q,
    post_apply_withdraw_context_p9q,
    record_shadow_readiness_p9q,
)


DESIGNATED_OPERATOR = "op-shadow-owner"
OTHER_OPERATOR = "op-someone-else"
OPERATOR_DISPLAY_NAME = "Shadow Rollout Owner"

COOLDOWN_SECONDS = DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS
TTL_SECONDS = DEFAULT_AUTHORIZATION_TTL_SECONDS

P9R_NOW = P9Q_NOW
P9R_BEFORE_COOLDOWN = P9R_NOW + timedelta(seconds=COOLDOWN_SECONDS - 1)
P9R_AT_COOLDOWN = P9R_NOW + timedelta(seconds=COOLDOWN_SECONDS)
P9R_AFTER_COOLDOWN = P9R_NOW + timedelta(minutes=30)
P9R_AT_TTL = P9R_NOW + timedelta(seconds=TTL_SECONDS)
P9R_AFTER_TTL = P9R_NOW + timedelta(seconds=TTL_SECONDS + 1)


def p9r_policy(**overrides) -> ShadowActivationAuthorizationPolicy:
    payload = {"designated_operator_principal_id": DESIGNATED_OPERATOR, **overrides}
    return ShadowActivationAuthorizationPolicy.model_validate(payload)


class ShadowActivationAuthorizationContext:
    def __init__(self, *, readiness_ctx, stored, journal_path, policy) -> None:
        self.readiness_ctx = readiness_ctx
        self.stored = stored
        self.journal_path = journal_path
        self.policy = policy

    @property
    def readiness_id(self) -> str:
        return self.stored.evidence.readiness_id

    @property
    def live_lineage(self):
        return self.readiness_ctx.live_lineage

    @property
    def source_gate(self):
        return self.readiness_ctx.source_gate

    @property
    def journal_state(self):
        return replay_shadow_activation_authorization_journal(self.journal_path)


async def _context_from(readiness_ctx, session, tmp_path, *, now, name: str):
    _receipt, evidence, _lineage = await record_shadow_readiness_p9q(
        session, readiness_ctx, now=now
    )
    stored = await ShadowActivationReadinessRepository(
        session
    ).get_shadow_activation_readiness(
        evidence.readiness_id,
        now=now,
        live_activation_lineage=readiness_ctx.live_lineage,
    )
    return ShadowActivationAuthorizationContext(
        readiness_ctx=readiness_ctx,
        stored=stored,
        journal_path=tmp_path / f"{name}.jsonl",
        policy=p9r_policy(),
    )


async def clean_context_p9r(session, tmp_path, *, now: datetime = P9R_NOW):
    """A currently READY_CANDIDATE P9Q source and an empty SHAA journal."""
    readiness_ctx = await clean_context_p9q(session, tmp_path, now=now)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=now, name="p9r-authorization"
    )


async def blocked_context_p9r(session, tmp_path):
    """P9Q resolves to SHADOW_ACTIVATION_READINESS_BLOCKED."""
    readiness_ctx = await blocked_p9o_context_p9q(session, tmp_path)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=P9R_NOW, name="p9r-blocked"
    )


async def disputed_context_p9r(session, tmp_path):
    """P9L dispute surfaces through P9Q as SHADOW_ACTIVATION_READINESS_DISPUTED."""
    readiness_ctx = await later_p9l_dispute_context_p9q(session, tmp_path)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=P9R_NOW, name="p9r-disputed"
    )


async def post_apply_revoked_context_p9r(session, tmp_path):
    """P9P records a post-apply WITHDRAW of the P9M authorization."""
    readiness_ctx = await post_apply_withdraw_context_p9q(session, tmp_path)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=P9R_NOW, name="p9r-revoked"
    )


async def reload_readiness(ctx, session, *, now: datetime, live_lineage=None):
    """Fresh-read P9Q exactly the way the gate does on every operation."""
    return await ShadowActivationReadinessRepository(
        session
    ).get_shadow_activation_readiness(
        ctx.readiness_id,
        now=now,
        live_activation_lineage=(
            ctx.live_lineage if live_lineage is None else live_lineage
        ),
    )


async def dispute_readiness(ctx, session, *, now: datetime, operator_name="carol"):
    await ShadowActivationReadinessRepository(
        session
    ).record_shadow_activation_readiness_review(
        ctx.readiness_id,
        operator_name=operator_name,
        decision=ShadowActivationReadinessReviewDecision.DISPUTE,
        reason="hold shadow activation",
        now=now,
        live_activation_lineage=ctx.live_lineage,
    )


def make_action(
    ctx,
    action: ShadowActivationAuthorizationActionType,
    *,
    now: datetime,
    operator_principal_id: str = DESIGNATED_OPERATOR,
    reason: str = "single operator two-step",
    stored=None,
    policy: ShadowActivationAuthorizationPolicy | None = None,
    live_lineage=None,
    journal_state=None,
    operator_display_name: str | None = OPERATOR_DISPLAY_NAME,
):
    return make_shadow_activation_authorization_action(
        ctx.stored if stored is None else stored,
        action,
        now=now,
        operator_principal_id=operator_principal_id,
        operator_display_name=operator_display_name,
        reason=reason,
        policy=ctx.policy if policy is None else policy,
        journal_state=ctx.journal_state if journal_state is None else journal_state,
        live_activation_lineage=(
            ctx.live_lineage if live_lineage is None else live_lineage
        ),
    )


def append_action(ctx, action: ShadowActivationAuthorizationActionType, **kwargs):
    record = make_action(ctx, action, **kwargs)
    append_shadow_activation_authorization_action(ctx.journal_path, record)
    return record


def initiate(ctx, *, now: datetime = P9R_NOW, **kwargs):
    return append_action(
        ctx, ShadowActivationAuthorizationActionType.INITIATE, now=now, **kwargs
    )


def confirm(ctx, *, now: datetime = P9R_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, ShadowActivationAuthorizationActionType.CONFIRM, now=now, **kwargs
    )


def reject(ctx, *, now: datetime = P9R_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, ShadowActivationAuthorizationActionType.REJECT, now=now, **kwargs
    )


def withdraw(ctx, *, now: datetime = P9R_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, ShadowActivationAuthorizationActionType.WITHDRAW, now=now, **kwargs
    )


def drifted_lineage(ctx, action: RankingActivationAction, *, now: datetime = P9R_NOW):
    """Extend the live P8U journal so its head is no longer the ARM_DRY_RUN CRAT."""
    co_operator = (
        operator(action, name="risk-op")
        if action is RankingActivationAction.ACTIVATE_SHADOW
        else None
    )
    transition = build_ranking_activation_transition(
        action,
        now=now,
        operator_action=operator(action),
        co_operator_action=co_operator,
        previous_transition=ctx.live_lineage[-1],
        p8t_gate=ctx.source_gate,
    )
    return [*ctx.live_lineage, transition]


__all__ = [
    "COOLDOWN_SECONDS",
    "DESIGNATED_OPERATOR",
    "OPERATOR_DISPLAY_NAME",
    "OTHER_OPERATOR",
    "P9R_AFTER_COOLDOWN",
    "P9R_AFTER_TTL",
    "P9R_AT_COOLDOWN",
    "P9R_AT_TTL",
    "P9R_BEFORE_COOLDOWN",
    "P9R_NOW",
    "TTL_SECONDS",
    "ShadowActivationAuthorizationContext",
    "append_action",
    "blocked_context_p9r",
    "clean_context_p9r",
    "confirm",
    "dispute_readiness",
    "disputed_context_p9r",
    "drifted_lineage",
    "initiate",
    "make_action",
    "p9r_policy",
    "post_apply_revoked_context_p9r",
    "reject",
    "reload_readiness",
    "withdraw",
]
