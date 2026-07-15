"""P9U fixtures: a real P9T close, plus everything P9U needs to gate capture readiness.

Everything runs against one database so the P9Q/P9R/P9S/P9T sources are genuine. Every
timestamp is fixed and timezone-aware and ``now`` is always injected -- no P9U helper
reads the wall clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from backend.portfolio.factor_candidate_dualwrite_capture_models import (
    CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION,
    ShadowComparisonPolicy,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    build_dual_write_capture_readiness_evidence,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    capture_prerequisites_policy_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_repository import (
    ShadowDualWriteCaptureReadinessRepository,
)
from backend.tests.p9t_fixtures import (
    DESIGNATED_OPERATOR,
    OTHER_OPERATOR,
    P9T_NOW,
    applied_context_p9t,
    blocked_context_p9t,
    extend_live_lineage,
    record_p9t,
)
from backend.tests.p9s_fixtures import P9S_NOW


P9U_NOW = P9T_NOW + timedelta(minutes=10)
OPERATOR_PRINCIPAL = DESIGNATED_OPERATOR


class DualWriteCaptureReadinessContext:
    def __init__(self, *, p9t_ctx, live_lineage, prerequisites) -> None:
        self.p9t_ctx = p9t_ctx
        self.live_lineage = live_lineage
        self.prerequisites = prerequisites

    @property
    def apply_id(self) -> str:
        return self.p9t_ctx.apply_id

    @property
    def sate(self):
        return self.p9t_ctx.evidence


def capture_prerequisites(
    sate,
    *,
    session_key: str = "dual-write-capture-2026-07-15",
    minimum_observation_count: int = 10,
    **overrides,
) -> DualWriteCapturePrerequisites:
    policy = ShadowComparisonPolicy()
    payload = {
        "shadow_output_schema_version": CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION,
        "capture_schema_version": CANDIDATE_DUALWRITE_CAPTURE_SCHEMA_VERSION,
        "comparison_schema_version": CANDIDATE_SHADOW_DUALWRITE_SCHEMA_VERSION,
        "capture_policy_fingerprint": capture_prerequisites_policy_fingerprint(
            policy.model_dump(mode="json")
        ),
        "bound_activation_transition_id": sate.applied_transition_id,
        "bound_source_gate_id": sate.source_gate_id,
        "bound_adoption_id": sate.adoption_id,
        "bound_policy_fingerprint": sate.policy_fingerprint,
        "minimum_observation_count": minimum_observation_count,
        "capture_session_key": session_key,
    }
    payload.update(overrides)
    return DualWriteCapturePrerequisites.model_validate(payload)


async def ready_context_p9u(session, tmp_path, *, now: datetime = P9S_NOW):
    """A genuine P9T close whose live P8U is still SHADOW_ACTIVE at the P9S CRAT."""
    p9t_ctx = await applied_context_p9t(session, tmp_path, now=now)
    await record_p9t(session, p9t_ctx, now=P9U_NOW)
    return DualWriteCaptureReadinessContext(
        p9t_ctx=p9t_ctx,
        live_lineage=list(p9t_ctx.transition_lineage),
        prerequisites=capture_prerequisites(p9t_ctx.evidence),
    )


async def blocked_context_p9u(session, tmp_path, *, now: datetime = P9S_NOW):
    """A P9T apply refused because a foreign principal attempted it."""
    p9t_ctx = await blocked_context_p9t(session, tmp_path, now=now)
    await record_p9t(session, p9t_ctx, now=P9U_NOW)
    return DualWriteCaptureReadinessContext(
        p9t_ctx=p9t_ctx,
        live_lineage=list(p9t_ctx.transition_lineage),
        prerequisites=capture_prerequisites(p9t_ctx.evidence)
        if p9t_ctx.evidence.applied_transition_id
        else None,
    )


async def build_and_record_p9u(
    session,
    ctx: DualWriteCaptureReadinessContext,
    *,
    now: datetime = P9U_NOW,
    live_lineage=None,
    prerequisites=None,
    current_gate=None,
):
    live = ctx.live_lineage if live_lineage is None else live_lineage
    prereq = ctx.prerequisites if prerequisites is None else prerequisites
    stored_p9t = await ShadowActivationTransitionRepository(
        session
    ).get_shadow_activation_transition_apply(
        ctx.apply_id, now=now, live_activation_lineage=live
    )
    evidence, lineage = build_dual_write_capture_readiness_evidence(
        stored_p9t,
        prereq,
        evaluated_at=now,
        generated_at=now,
        current_source_gate=current_gate,
    )
    receipt = await ShadowDualWriteCaptureReadinessRepository(
        session
    ).record_shadow_dual_write_capture_readiness(evidence, lineage=lineage, now=now)
    return evidence, lineage, receipt


async def get_p9u(
    session,
    readiness_id: str,
    *,
    now: datetime = P9U_NOW,
    live_lineage=None,
    prerequisites=None,
):
    return await ShadowDualWriteCaptureReadinessRepository(
        session
    ).get_shadow_dual_write_capture_readiness(
        readiness_id,
        now=now,
        live_activation_lineage=live_lineage,
        prerequisites=prerequisites,
    )


__all__ = [
    "DESIGNATED_OPERATOR",
    "OPERATOR_PRINCIPAL",
    "OTHER_OPERATOR",
    "P9U_NOW",
    "DualWriteCaptureReadinessContext",
    "blocked_context_p9u",
    "build_and_record_p9u",
    "capture_prerequisites",
    "extend_live_lineage",
    "get_p9u",
    "ready_context_p9u",
]
