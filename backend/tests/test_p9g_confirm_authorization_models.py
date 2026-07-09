from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_confirm_authorization_persistence_contracts import (
    ConfirmAuthorizationPersistenceContractError,
    assert_action_chain_valid,
    assert_activation_binding_valid,
    assert_activation_lineage_valid,
    assert_candidate_binding_valid,
    assert_confirm_authorization_bindings,
    assert_confirm_authorization_persistable,
    assert_snapshot_consistent,
)
from backend.portfolio.factor_candidate_confirm_authorization_persistence_models import (
    ConfirmAuthorizationPersistenceStatus as Status,
    _FALSE_FLAG_KEYS,
    build_snapshot,
    is_confirm_authorization_granted,
    confirm_authorization_false_flags,
    snapshot_prefix_length,
)
from backend.portfolio.factor_candidate_confirm_authorization_review_rules import (
    evaluate_confirm_authorization_status,
)
from backend.tests.p9g_fixtures import (
    P9G_AFTER_TTL,
    P9G_NOW,
    authorized_context_p9g,
    pending_context,
    rejected_after_evidence_context,
    withdrawn_after_evidence_context,
)


def test_p8z_is_a_gate_so_every_flag_is_pinned():
    """Unlike P9B/P9E, transition_applied is pinned false here too."""
    assert "transition_applied" in _FALSE_FLAG_KEYS
    assert "rollback_executed" in _FALSE_FLAG_KEYS
    assert "rollback_execution_allowed" in _FALSE_FLAG_KEYS
    assert "candidate_selection_replacement_allowed" in _FALSE_FLAG_KEYS
    assert len(_FALSE_FLAG_KEYS) == 25


def test_false_flags_all_false(tmp_path):
    item = authorized_context_p9g(tmp_path)
    flags = confirm_authorization_false_flags(item.evidence)
    assert len(flags) == 25
    assert all(value is False for value in flags.values())


def test_persistable_and_granted(tmp_path):
    item = authorized_context_p9g(tmp_path)
    assert_confirm_authorization_persistable(item.evidence)
    assert is_confirm_authorization_granted(item.evidence) is True


def test_pending_is_not_granted(tmp_path):
    item = pending_context(tmp_path)
    assert is_confirm_authorization_granted(item.evidence) is False


def test_snapshot_prefix_is_the_shortest_match(tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    assert len(item.actions) == 3
    assert snapshot_prefix_length(item.actions, item.evidence) == 2


def test_snapshot_prefix_none_for_foreign_journal(tmp_path):
    authorized = authorized_context_p9g(tmp_path / "a")
    pending = pending_context(tmp_path / "b")
    # The AUTHORIZED evidence cannot be a snapshot of a one-approval journal.
    assert snapshot_prefix_length(pending.actions, authorized.evidence) is None
    with pytest.raises(ConfirmAuthorizationPersistenceContractError) as exc:
        assert_snapshot_consistent(authorized.evidence, pending.actions)
    assert "SNAPSHOT_NOT_IN_JOURNAL" in str(exc.value)


def test_build_snapshot_identifies_the_revoking_action(tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    snapshot = build_snapshot(item.actions, 2)
    assert snapshot.total_action_count == 3
    assert snapshot.post_evidence_action_count == 1
    assert snapshot.revoked_after_evidence is True
    assert snapshot.revoking_action.value == "WITHDRAW"
    assert snapshot.revoking_operator_name == "carol"


def test_bindings_validate(tmp_path):
    item = authorized_context_p9g(tmp_path)
    assert_action_chain_valid(item.actions)
    assert_candidate_binding_valid(item.evidence, item.actions)
    assert_activation_lineage_valid(item.activation_lineage)
    assert_activation_binding_valid(item.evidence, item.activation_lineage)
    assert assert_confirm_authorization_bindings(
        item.evidence, item.actions, item.activation_lineage
    ) == 2


def test_candidate_binding_mismatch_detected(tmp_path):
    item = authorized_context_p9g(tmp_path)
    foreign = item.evidence.model_construct(
        **{**item.evidence.model_dump(mode="python"), "candidate_fingerprint": "f" * 64}
    )
    with pytest.raises(ConfirmAuthorizationPersistenceContractError) as exc:
        assert_candidate_binding_valid(foreign, item.actions)
    assert "CANDIDATE_BINDING_MISMATCH" in str(exc.value)


def test_activation_binding_mismatch_detected(tmp_path):
    item = authorized_context_p9g(tmp_path)
    truncated = item.activation_lineage[:-1]  # head is DRY_RUN_ARMED
    with pytest.raises(ConfirmAuthorizationPersistenceContractError) as exc:
        assert_activation_binding_valid(item.evidence, truncated)
    assert "BINDING_MISMATCH" in str(exc.value)


def test_empty_activation_lineage_rejected(tmp_path):
    item = authorized_context_p9g(tmp_path)
    with pytest.raises(ConfirmAuthorizationPersistenceContractError) as exc:
        assert_activation_lineage_valid([])
    assert "ACTIVATION_LINEAGE_EMPTY" in str(exc.value)


def test_action_chain_rejects_action_after_terminal(tmp_path):
    item = withdrawn_after_evidence_context(tmp_path)
    # approve, approve, withdraw, <anything> would be illegal; simulate by reordering.
    reordered = [item.actions[2], item.actions[0]]
    with pytest.raises(ConfirmAuthorizationPersistenceContractError):
        assert_action_chain_valid(reordered)


def test_empty_action_chain_is_legitimate():
    """A PENDING authorization with zero approvals has an empty journal."""
    assert_action_chain_valid([])


def test_status_resolution_order(tmp_path):
    granted = authorized_context_p9g(tmp_path / "granted")
    snapshot = build_snapshot(granted.actions, 2)
    assert (
        evaluate_confirm_authorization_status(granted.evidence, snapshot, now=P9G_NOW)
        is Status.AUTHORIZATION_ACTIVE
    )
    assert (
        evaluate_confirm_authorization_status(
            granted.evidence, snapshot, now=P9G_AFTER_TTL
        )
        is Status.AUTHORIZATION_EXPIRED
    )

    revoked = withdrawn_after_evidence_context(tmp_path / "revoked")
    revoked_snapshot = build_snapshot(revoked.actions, 2)
    # Revocation outranks expiry.
    assert (
        evaluate_confirm_authorization_status(
            revoked.evidence, revoked_snapshot, now=P9G_AFTER_TTL
        )
        is Status.AUTHORIZATION_REVOKED
    )

    never = rejected_after_evidence_context(tmp_path / "never")
    never_snapshot = build_snapshot(never.actions, 1)
    # Not-granted outranks everything.
    assert (
        evaluate_confirm_authorization_status(
            never.evidence, never_snapshot, now=P9G_NOW
        )
        is Status.AUTHORIZATION_NOT_GRANTED
    )


def test_naive_now_rejected(tmp_path):
    from datetime import datetime

    item = authorized_context_p9g(tmp_path)
    snapshot = build_snapshot(item.actions, 2)
    with pytest.raises(ValueError):
        evaluate_confirm_authorization_status(
            item.evidence, snapshot, now=datetime(2026, 7, 8, 12, 0)
        )
