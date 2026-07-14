"""P9S fixtures: a fully authorized P9R cycle, ready for one ACTIVATE_SHADOW apply.

One canonical operator principal performs INITIATE, waits out the cooldown, performs
CONFIRM, and then applies. Every timestamp is fixed and timezone-aware; ``now`` is
always injected -- no P9S helper reads the wall clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_shadow_activation_authorization_gate import (
    evaluate_shadow_activation_authorization,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    replay_shadow_activation_authorization_journal,
)
from backend.tests.p9r_fixtures import (
    DESIGNATED_OPERATOR,
    OPERATOR_DISPLAY_NAME,
    OTHER_OPERATOR,
    P9R_AFTER_COOLDOWN,
    P9R_AT_TTL,
    P9R_NOW,
    clean_context_p9r,
    confirm,
    initiate,
    reload_readiness,
    withdraw,
)


P9S_NOW = P9R_AFTER_COOLDOWN + timedelta(minutes=5)
P9S_AFTER_TTL = P9R_AT_TTL + timedelta(seconds=1)

APPLY_REASON = "activate shadow dual-write"


class ActivateShadowContext:
    def __init__(self, *, r_ctx, authorization, tmp_path) -> None:
        self.r_ctx = r_ctx
        self.authorization = authorization
        self.tmp_path = tmp_path

    @property
    def activation_journal(self):
        return self.r_ctx.readiness_ctx.activation_journal

    @property
    def authorization_journal(self):
        return self.r_ctx.journal_path

    @property
    def source_gate(self):
        return self.r_ctx.source_gate

    @property
    def readiness_id(self) -> str:
        return self.r_ctx.readiness_id

    @property
    def apply_manifest(self):
        return self.tmp_path / "p9s-apply.jsonl"

    def evaluate_authorization(self, *, now: datetime, stored=None, live_lineage=None):
        return evaluate_shadow_activation_authorization(
            self.r_ctx.stored if stored is None else stored,
            journal_state=replay_shadow_activation_authorization_journal(
                self.authorization_journal
            ),
            activation_lineage=(
                self.r_ctx.live_lineage if live_lineage is None else live_lineage
            ),
            now=now,
            policy=self.r_ctx.policy,
        )


async def authorized_context_p9s(session, tmp_path, *, now: datetime = P9S_NOW):
    """P9R INITIATE -> cooldown -> CONFIRM by the one designated operator."""
    r_ctx = await clean_context_p9r(session, tmp_path)
    initiate(r_ctx, now=P9R_NOW)
    confirm(r_ctx, now=P9R_AFTER_COOLDOWN)
    ctx = ActivateShadowContext(r_ctx=r_ctx, authorization=None, tmp_path=tmp_path)
    ctx.authorization = ctx.evaluate_authorization(now=now)
    return ctx


async def withdrawn_context_p9s(session, tmp_path, *, now: datetime = P9S_NOW):
    """Authorized, then WITHDRAWn before the apply."""
    ctx = await authorized_context_p9s(session, tmp_path, now=now)
    withdraw(ctx.r_ctx, now=now, reason="revoke before apply")
    return ctx


def authorization_document(ctx) -> dict:
    from backend.portfolio.factor_candidate_shadow_activation_authorization_export import (
        export_shadow_activation_authorization_json,
    )

    return export_shadow_activation_authorization_json(ctx.authorization)


def source_gate_document(ctx) -> dict:
    from backend.portfolio.factor_candidate_ranking_rollout_export import (
        export_candidate_ranking_rollout_json,
    )

    return export_candidate_ranking_rollout_json(ctx.source_gate)


__all__ = [
    "APPLY_REASON",
    "DESIGNATED_OPERATOR",
    "OPERATOR_DISPLAY_NAME",
    "OTHER_OPERATOR",
    "P9S_AFTER_TTL",
    "P9S_NOW",
    "ActivateShadowContext",
    "authorization_document",
    "authorized_context_p9s",
    "reload_readiness",
    "source_gate_document",
    "withdrawn_context_p9s",
]
