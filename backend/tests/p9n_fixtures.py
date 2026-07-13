"""P9N fixtures: a P9M authorization ready for one P8U ARM_DRY_RUN apply."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
)
from backend.tests.p8u_fixtures import ready_gate
from backend.tests.p9m_fixtures import (
    P9M_NOW,
    NewRolloutStartAuthorizationContext,
    authorization_context,
    authorize_start,
)


P9N_NOW = P9M_NOW + timedelta(hours=2)
P9N_AFTER_TTL = P9M_NOW + timedelta(hours=25)


class ArmDryRunApplyContext:
    def __init__(
        self,
        *,
        start_ctx: NewRolloutStartAuthorizationContext,
        authorization,
        source_gate,
    ) -> None:
        self.start_ctx = start_ctx
        self.authorization = authorization
        self.source_gate = source_gate

    @property
    def activation_journal(self) -> Path:
        return self.start_ctx.activation_journal

    @property
    def authorization_journal(self) -> Path:
        return self.start_ctx.journal_path

    @property
    def readiness_id(self) -> str:
        return self.authorization.readiness_id

    def live_activation_lineage(self):
        return read_ranking_activation_journal(self.activation_journal)

    def source_gate_document(self) -> dict:
        return export_candidate_ranking_rollout_json(self.source_gate)


async def authorized_arm_dry_run_apply_context(
    upstream_session, readiness_session, tmp_path
) -> ArmDryRunApplyContext:
    """A persisted P9L ready candidate plus P9M NEW_ROLLOUT_START_AUTHORIZED."""
    start_ctx = await authorization_context(upstream_session, readiness_session, tmp_path)
    authorize_start(start_ctx)
    authorization = evaluate_start_authorization(start_ctx, now=P9N_NOW)
    assert (
        authorization.status
        is NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED
    )
    source_gate = ready_gate()
    head = start_ctx.live_activation_lineage()[-1]
    assert source_gate.gate_id == head.source_gate_id
    assert source_gate.output_fingerprint == head.source_gate_fingerprint
    assert source_gate.adoption_id == head.adoption_id
    return ArmDryRunApplyContext(
        start_ctx=start_ctx, authorization=authorization, source_gate=source_gate
    )


def evaluate_start_authorization(
    ctx: NewRolloutStartAuthorizationContext,
    *,
    now: datetime = P9N_NOW,
    live_lineage=None,
):
    return evaluate_new_rollout_start_authorization(
        ctx.stored,
        journal_state=replay_new_rollout_start_authorization_journal(ctx.journal_path),
        activation_lineage=live_lineage or ctx.live_activation_lineage(),
        now=now,
    )


def activation_transition_count(path: Path) -> int:
    return len(read_ranking_activation_journal(path))


def current_activation_state(path: Path):
    return replay_ranking_activation_journal(path)


__all__ = [
    "P9N_NOW",
    "P9N_AFTER_TTL",
    "ArmDryRunApplyContext",
    "authorized_arm_dry_run_apply_context",
    "evaluate_start_authorization",
    "activation_transition_count",
    "current_activation_state",
]
