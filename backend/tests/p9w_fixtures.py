"""P9W fixtures: authorized P9V evidence plus local P8V/P8W capture paths."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_apply_runner import (
    apply_dual_write_capture,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowComparisonPolicy,
)
from backend.tests.p8w_fixtures import (
    P8W_AS_OF,
    capture_policy,
    capture_rows,
    engine_legacy_scores,
)
from backend.tests.p9v_fixtures import (
    DESIGNATED_OPERATOR,
    P9V_AFTER_COOLDOWN,
    clean_context_p9v,
    confirm,
    initiate,
)


P9W_NOW = P9V_AFTER_COOLDOWN


class DualWriteCaptureApplyContext:
    def __init__(self, *, auth_ctx, authorization, root: Path) -> None:
        self.auth_ctx = auth_ctx
        self.authorization = authorization
        self.apply_journal_path = root / "p9w-apply.jsonl"
        self.store_path = root / "p8v-store.jsonl"
        self.report_path = root / "p8v-reports.jsonl"
        self.capture_manifest_path = root / "p8w-captures.jsonl"

    @property
    def stored(self):
        return self.auth_ctx.stored

    @property
    def prerequisites(self):
        return self.auth_ctx.prerequisites

    @property
    def live_state(self) -> RankingActivationJournalState:
        last = self.auth_ctx.live_lineage[-1]
        return RankingActivationJournalState(
            current_state=last.to_state,
            output_mode=last.output_mode,
            transition_count=len(self.auth_ctx.live_lineage),
            last_transition_id=last.transition_id,
            source_gate_id=last.source_gate_id,
            adoption_id=last.adoption_id,
        )


async def authorized_context_p9w(session, tmp_path, *, now: datetime = P9W_NOW):
    auth_ctx = await clean_context_p9v(session, tmp_path)
    initiate(auth_ctx)
    confirm(auth_ctx, now=now)
    authorization = evaluate_dual_write_capture_authorization(
        auth_ctx.stored,
        journal_state=replay_dual_write_capture_authorization_journal(
            auth_ctx.journal_path
        ),
        prerequisites=auth_ctx.prerequisites,
        now=now,
        policy=auth_ctx.policy,
    )
    return DualWriteCaptureApplyContext(
        auth_ctx=auth_ctx,
        authorization=authorization,
        root=tmp_path,
    )


def p9w_rows(count: int = 10):
    return capture_rows(count=count)


def apply_p9w(ctx: DualWriteCaptureApplyContext, **overrides):
    rows = overrides.pop("rows", p9w_rows())
    defaults = dict(
        stored_readiness=ctx.stored,
        authorization_evidence=ctx.authorization,
        authorization_journal_path=ctx.auth_ctx.journal_path,
        prerequisites=ctx.prerequisites,
        live_activation_state=ctx.live_state,
        as_of_date=P8W_AS_OF,
        rows=rows,
        policy=capture_policy(),
        now=P9W_NOW,
        apply_operator_principal_id=DESIGNATED_OPERATOR,
        apply_journal_path=ctx.apply_journal_path,
        store_path=ctx.store_path,
        report_path=ctx.report_path,
        capture_manifest_path=ctx.capture_manifest_path,
        legacy_scores=engine_legacy_scores(rows),
        comparison_policy=ShadowComparisonPolicy(),
        require_authorization_policy_match=False,
    )
    defaults.update(overrides)
    return apply_dual_write_capture(**defaults)


__all__ = [
    "DESIGNATED_OPERATOR",
    "P9W_NOW",
    "DualWriteCaptureApplyContext",
    "apply_p9w",
    "authorized_context_p9w",
    "p9w_rows",
]
