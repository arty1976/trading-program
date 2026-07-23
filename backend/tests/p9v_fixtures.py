"""P9V fixtures: a clean P9U candidate plus a single-operator DCAA journal."""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    make_dual_write_capture_authorization_action,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    append_dual_write_capture_authorization_action,
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DEFAULT_AUTHORIZATION_TTL_SECONDS,
    DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS,
    DualWriteCaptureAuthorizationActionType,
    DualWriteCaptureAuthorizationPolicy,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    capture_prerequisites_policy_fingerprint,
)
from backend.tests.p9u_fixtures import (
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9U_NOW,
    blocked_context_p9u,
    build_and_record_p9u,
    capture_prerequisites,
    get_p9u,
    ready_context_p9u,
)


OPERATOR_DISPLAY_NAME = "Dual Write Capture Owner"
COOLDOWN_SECONDS = DEFAULT_MINIMUM_CONFIRMATION_DELAY_SECONDS
TTL_SECONDS = DEFAULT_AUTHORIZATION_TTL_SECONDS

P9V_NOW = P9U_NOW + timedelta(minutes=10)
P9V_BEFORE_COOLDOWN = P9V_NOW + timedelta(seconds=COOLDOWN_SECONDS - 1)
P9V_AT_COOLDOWN = P9V_NOW + timedelta(seconds=COOLDOWN_SECONDS)
P9V_AFTER_COOLDOWN = P9V_NOW + timedelta(minutes=30)
P9V_AT_TTL = P9V_NOW + timedelta(seconds=TTL_SECONDS)
P9V_AFTER_TTL = P9V_NOW + timedelta(seconds=TTL_SECONDS + 1)


def p9v_policy(**overrides) -> DualWriteCaptureAuthorizationPolicy:
    payload = {"designated_operator_principal_id": DESIGNATED_OPERATOR, **overrides}
    return DualWriteCaptureAuthorizationPolicy.model_validate(payload)


class DualWriteCaptureAuthorizationContext:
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
    def prerequisites(self):
        return self.readiness_ctx.prerequisites

    @property
    def journal_state(self):
        return replay_dual_write_capture_authorization_journal(self.journal_path)


async def _context_from(readiness_ctx, session, tmp_path, *, now, name: str):
    evidence, _lineage, _receipt = await build_and_record_p9u(
        session, readiness_ctx, now=now
    )
    stored = await get_p9u(
        session,
        evidence.readiness_id,
        now=now,
        live_lineage=readiness_ctx.live_lineage,
        prerequisites=readiness_ctx.prerequisites,
    )
    return DualWriteCaptureAuthorizationContext(
        readiness_ctx=readiness_ctx,
        stored=stored,
        journal_path=tmp_path / f"{name}.jsonl",
        policy=p9v_policy(),
    )


async def clean_context_p9v(session, tmp_path, *, now: datetime = P9V_NOW):
    readiness_ctx = await ready_context_p9u(session, tmp_path)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=now, name="p9v-authorization"
    )


async def blocked_context_p9v(session, tmp_path):
    readiness_ctx = await blocked_context_p9u(session, tmp_path)
    return await _context_from(
        readiness_ctx, session, tmp_path, now=P9V_NOW, name="p9v-blocked"
    )


async def reload_readiness(ctx, session, *, now: datetime, prerequisites=None):
    return await get_p9u(
        session,
        ctx.readiness_id,
        now=now,
        live_lineage=ctx.live_lineage,
        prerequisites=ctx.prerequisites if prerequisites is None else prerequisites,
    )


def make_action(
    ctx,
    action: DualWriteCaptureAuthorizationActionType,
    *,
    now: datetime,
    operator_principal_id: str = DESIGNATED_OPERATOR,
    reason: str = "single operator two-step",
    stored=None,
    policy: DualWriteCaptureAuthorizationPolicy | None = None,
    prerequisites=None,
    journal_state=None,
    operator_display_name: str | None = OPERATOR_DISPLAY_NAME,
    **forbidden_requests,
):
    return make_dual_write_capture_authorization_action(
        ctx.stored if stored is None else stored,
        action,
        now=now,
        operator_principal_id=operator_principal_id,
        operator_display_name=operator_display_name,
        reason=reason,
        policy=ctx.policy if policy is None else policy,
        journal_state=ctx.journal_state if journal_state is None else journal_state,
        prerequisites=ctx.prerequisites if prerequisites is None else prerequisites,
        **forbidden_requests,
    )


def append_action(ctx, action: DualWriteCaptureAuthorizationActionType, **kwargs):
    record = make_action(ctx, action, **kwargs)
    append_dual_write_capture_authorization_action(ctx.journal_path, record)
    return record


def initiate(ctx, *, now: datetime = P9V_NOW, **kwargs):
    return append_action(
        ctx, DualWriteCaptureAuthorizationActionType.INITIATE, now=now, **kwargs
    )


def confirm(ctx, *, now: datetime = P9V_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, DualWriteCaptureAuthorizationActionType.CONFIRM, now=now, **kwargs
    )


def reject(ctx, *, now: datetime = P9V_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, DualWriteCaptureAuthorizationActionType.REJECT, now=now, **kwargs
    )


def withdraw(ctx, *, now: datetime = P9V_AFTER_COOLDOWN, **kwargs):
    return append_action(
        ctx, DualWriteCaptureAuthorizationActionType.WITHDRAW, now=now, **kwargs
    )


def drifted_prerequisites(ctx, **overrides):
    payload = {
        "capture_policy_fingerprint": "0" * 64,
        **overrides,
    }
    return capture_prerequisites(ctx.readiness_ctx.sate, **payload)


def changed_prerequisite_policy(ctx):
    return drifted_prerequisites(
        ctx,
        capture_policy_fingerprint=capture_prerequisites_policy_fingerprint(
            {"changed": True}
        ),
    )


__all__ = [
    "DESIGNATED_OPERATOR",
    "OTHER_OPERATOR",
    "P9V_AFTER_COOLDOWN",
    "P9V_AFTER_TTL",
    "P9V_AT_COOLDOWN",
    "P9V_AT_TTL",
    "P9V_BEFORE_COOLDOWN",
    "P9V_NOW",
    "blocked_context_p9v",
    "changed_prerequisite_policy",
    "clean_context_p9v",
    "confirm",
    "initiate",
    "make_action",
    "p9v_policy",
    "reject",
    "reload_readiness",
    "withdraw",
]
