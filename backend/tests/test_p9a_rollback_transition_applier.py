from __future__ import annotations

from datetime import timedelta

import pytest

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
    RankingRolloutActivationState,
    RankingRolloutOutputMode,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RollbackAuthorizationStatus,
)
from backend.portfolio.factor_candidate_rollback_transition_applier import (
    CandidateRollbackTransitionApplyError,
    apply_request_rollback_transition,
    preflight_rollback_transition_apply,
)
from backend.portfolio.factor_candidate_rollback_transition_contracts import (
    CandidateRollbackTransitionContractError,
    assert_rollback_transition_applied,
)
from backend.portfolio.factor_candidate_rollback_transition_models import (
    RollbackTransitionApplyStatus as Status,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    replay_rollback_authorization_journal,
)
from backend.tests.p8z_fixtures import record_action
from backend.tests.p9a_fixtures import (
    P8Z_NOW,
    P9A_NOW,
    activation_transition_count,
    alternate_shadow_active_chain,
    authorized_context,
)


def _apply(ctx, *, operator="alice", now=P9A_NOW, manifest=None, **kwargs):
    return apply_request_rollback_transition(
        ctx.authorization,
        activation_journal_path=ctx.activation_journal,
        authorization_journal_path=ctx.authorization_journal,
        applier_operator_name=operator,
        reason="authorized rollback request",
        now=now,
        apply_manifest_path=manifest,
        **kwargs,
    )


def test_apply_advances_p8u_journal_via_the_machine(tmp_path):
    ctx = authorized_context(tmp_path)
    assert ctx.authorization.status is RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED
    before = activation_transition_count(ctx.activation_journal)

    result = _apply(ctx)
    evidence = result.evidence

    assert evidence.status is Status.ROLLBACK_REQUESTED_APPLIED
    assert evidence.transition_applied is True
    assert evidence.applied_transition_id == result.transition.transition_id
    assert evidence.resulting_activation_state is RankingRolloutActivationState.ROLLBACK_REQUESTED
    assert evidence.resulting_output_mode is RankingRolloutOutputMode.LEGACY_ONLY
    assert_rollback_transition_applied(evidence)

    # The transition really came from the P8U machine and extends its chain.
    assert result.transition.action is RankingActivationAction.REQUEST_ROLLBACK
    assert result.transition.from_state is RankingRolloutActivationState.SHADOW_ACTIVE
    assert result.transition.previous_transition_id == ctx.head.transition_id
    assert activation_transition_count(ctx.activation_journal) == before + 1

    state = replay_ranking_activation_journal(ctx.activation_journal)
    assert state.current_state is RankingRolloutActivationState.ROLLBACK_REQUESTED
    assert state.output_mode is RankingRolloutOutputMode.LEGACY_ONLY


def test_apply_never_executes_a_rollback(tmp_path):
    ctx = authorized_context(tmp_path)
    evidence = _apply(ctx).evidence
    assert evidence.rollback_executed is False
    assert evidence.rollback_execution_allowed is False
    assert evidence.candidate_selection_replacement_allowed is False
    assert evidence.ranking_replacement_allowed is False
    assert evidence.ranking_application_allowed is False
    assert evidence.submitted is False
    assert evidence.oms_submit_attempted is False
    assert evidence.kis_path_allowed is False
    assert evidence.network_calls == 0
    assert "P9A_NO_SYSTEM_ROLLBACK_EXECUTED" in evidence.reason_codes


def test_double_apply_is_blocked_and_journal_unchanged(tmp_path):
    ctx = authorized_context(tmp_path)
    _apply(ctx)
    after_first = activation_transition_count(ctx.activation_journal)

    result = _apply(ctx)
    assert result.evidence.status is Status.APPLY_BLOCKED
    assert result.transition is None
    assert result.evidence.transition_applied is False
    assert "P9A_ACTIVATION_STATE_NOT_SHADOW_ACTIVE" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == after_first


def test_expired_authorization_blocks_and_leaves_journal_untouched(tmp_path):
    ctx = authorized_context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    result = _apply(ctx, now=P8Z_NOW + timedelta(hours=25))
    assert result.evidence.status is Status.APPLY_BLOCKED
    assert result.evidence.authorization_within_ttl is False
    assert "P9A_AUTHORIZATION_EXPIRED" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


def test_withdrawn_after_authorization_blocks(tmp_path):
    """The evidence snapshot says AUTHORIZED, but the journal now says WITHDRAWN."""
    ctx = authorized_context(tmp_path)
    record_action(
        ctx.authorization_journal,
        ctx.candidate,
        "WITHDRAW",
        operator_name="carol",
        now=P8Z_NOW + timedelta(hours=2),
    )
    before = activation_transition_count(ctx.activation_journal)
    result = _apply(ctx)
    assert result.evidence.status is Status.APPLY_BLOCKED
    assert result.evidence.authorization_still_authorized is False
    assert "P9A_AUTHORIZATION_REVOKED_OR_MISMATCHED" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


def test_applier_must_be_an_approver(tmp_path):
    ctx = authorized_context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    result = _apply(ctx, operator="mallory")
    assert result.evidence.status is Status.APPLY_BLOCKED
    assert "P9A_APPLIER_NOT_APPROVER" in result.evidence.reason_codes
    assert activation_transition_count(ctx.activation_journal) == before


def test_both_approvers_may_apply(tmp_path):
    ctx = authorized_context(tmp_path)
    result = _apply(ctx, operator="bob")
    assert result.evidence.status is Status.ROLLBACK_REQUESTED_APPLIED
    assert result.evidence.applier_operator_name == "bob"


def test_stale_transition_binding_blocks_in_preflight(tmp_path):
    """Same gate and adoption, different SHADOW_ACTIVE head -> CRAT mismatch only."""
    ctx = authorized_context(tmp_path)
    alternate = alternate_shadow_active_chain()
    preflight = preflight_rollback_transition_apply(
        ctx.authorization,
        activation_transitions=alternate,
        authorization_state=replay_rollback_authorization_journal(
            ctx.authorization_journal
        ),
        applier_operator_name="alice",
        now=P9A_NOW,
    )
    assert preflight.blocked is True
    assert preflight.binding_verified is False
    assert preflight.source_state_ok is True  # still SHADOW_ACTIVE
    assert "P9A_ACTIVATION_TRANSITION_BINDING_MISMATCH" in preflight.reason_codes
    assert "P9A_ADOPTION_BINDING_MISMATCH" not in preflight.reason_codes
    assert "P9A_SOURCE_GATE_BINDING_MISMATCH" not in preflight.reason_codes


def test_preflight_passes_on_a_clean_context(tmp_path):
    ctx = authorized_context(tmp_path)
    from backend.portfolio.factor_candidate_ranking_activation_manifest import (
        read_ranking_activation_journal,
    )

    preflight = preflight_rollback_transition_apply(
        ctx.authorization,
        activation_transitions=read_ranking_activation_journal(ctx.activation_journal),
        authorization_state=replay_rollback_authorization_journal(
            ctx.authorization_journal
        ),
        applier_operator_name="alice",
        now=P9A_NOW,
    )
    assert preflight.blocked is False
    assert preflight.binding_verified is True
    assert preflight.still_authorized is True
    assert preflight.within_ttl is True
    assert "P9A_APPLY_PRECONDITIONS_MET" in preflight.reason_codes
    # Preflight touched nothing.
    assert activation_transition_count(ctx.activation_journal) == 2


@pytest.mark.parametrize(
    "kwargs,marker",
    [
        ({"rollback_execution_requested": True}, "ROLLBACK_EXECUTION_FORBIDDEN"),
        ({"candidate_selection_replacement_requested": True}, "SELECTION_REPLACEMENT_FORBIDDEN"),
        ({"ranking_replacement_requested": True}, "RANKING_REPLACEMENT_FORBIDDEN"),
    ],
)
def test_forbidden_requests_rejected_before_any_journal_write(tmp_path, kwargs, marker):
    ctx = authorized_context(tmp_path)
    before = activation_transition_count(ctx.activation_journal)
    with pytest.raises(CandidateRollbackTransitionApplyError) as exc:
        _apply(ctx, **kwargs)
    assert marker in str(exc.value)
    assert activation_transition_count(ctx.activation_journal) == before


def test_naive_now_rejected(tmp_path):
    from datetime import datetime

    ctx = authorized_context(tmp_path)
    with pytest.raises(CandidateRollbackTransitionApplyError) as exc:
        _apply(ctx, now=datetime(2026, 7, 8, 12, 0))
    assert "TIME_NOT_AWARE" in str(exc.value)


def test_blocked_evidence_fails_the_applied_contract(tmp_path):
    ctx = authorized_context(tmp_path)
    result = _apply(ctx, operator="mallory")
    with pytest.raises(CandidateRollbackTransitionContractError) as exc:
        assert_rollback_transition_applied(result.evidence)
    assert "TRANSITION_NOT_APPLIED" in str(exc.value)


def test_apply_records_manifest(tmp_path):
    from backend.portfolio.factor_candidate_rollback_transition_manifest import (
        read_applied_transition_ids,
        read_rollback_transition_apply_manifest,
    )

    ctx = authorized_context(tmp_path)
    manifest = tmp_path / "apply.jsonl"
    result = _apply(ctx, manifest=manifest)
    records = read_rollback_transition_apply_manifest(manifest)
    assert [r.apply_id for r in records] == [result.evidence.apply_id]
    assert read_applied_transition_ids(manifest) == [result.transition.transition_id]


def test_blocked_apply_is_also_recorded(tmp_path):
    from backend.portfolio.factor_candidate_rollback_transition_manifest import (
        read_applied_transition_ids,
        read_rollback_transition_apply_manifest,
    )

    ctx = authorized_context(tmp_path)
    manifest = tmp_path / "apply.jsonl"
    _apply(ctx, operator="mallory", manifest=manifest)
    records = read_rollback_transition_apply_manifest(manifest)
    assert len(records) == 1
    assert records[0].status is Status.APPLY_BLOCKED
    assert read_applied_transition_ids(manifest) == []
