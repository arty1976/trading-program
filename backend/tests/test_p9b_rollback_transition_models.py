from __future__ import annotations

import pytest

from backend.portfolio.factor_candidate_rollback_transition_persistence_contracts import (
    RollbackTransitionPersistenceContractError,
    assert_apply_binding_valid,
    assert_lineage_chain_valid,
    assert_preflight_persistable,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_models import (
    CONFIRM_ACTION,
    CONFIRM_FROM_STATE,
    CONFIRM_TO_STATE,
    ConfirmRollbackReviewCandidate,
    RollbackTransitionPreflightEvidence,
    RollbackTransitionReview,
    RollbackTransitionReviewDecision,
    _FALSE_FLAG_KEYS,
    rollback_transition_false_flags,
    rollback_transition_review_fingerprint,
)
from backend.portfolio.factor_candidate_rollback_transition_persistence_export import (
    export_stored_preflight_json,
)
from backend.portfolio.factor_candidate_rollback_transition_review_rules import (
    build_confirm_rollback_candidate,
)
from backend.tests.p9b_fixtures import (
    P9B_NOW,
    applied_context,
    blocked_context,
    preflight_evidence,
)


def _review(apply_id: str, decision: str, operator: str = "alice"):
    payload = {
        "apply_id": apply_id,
        "operator_name": operator,
        "decision": RollbackTransitionReviewDecision(decision).value,
        "reason": "reviewed",
        "reviewed_at": P9B_NOW,
    }
    return RollbackTransitionReview(
        review_id="RTRR-" + rollback_transition_review_fingerprint(payload)[:24], **payload
    )


def test_confirm_pins_match_the_p8u_enum():
    assert CONFIRM_ACTION == "CONFIRM_ROLLBACK"
    assert CONFIRM_FROM_STATE == "ROLLBACK_REQUESTED"
    assert CONFIRM_TO_STATE == "ROLLED_BACK"


def test_transition_applied_is_not_a_persisted_false_flag():
    """P9A may set transition_applied true, so P9B must not pin it false."""
    assert "transition_applied" not in _FALSE_FLAG_KEYS
    assert "rollback_executed" in _FALSE_FLAG_KEYS
    assert "candidate_selection_replacement_allowed" in _FALSE_FLAG_KEYS


def test_false_flags_all_false_on_applied_evidence(tmp_path):
    applied = applied_context(tmp_path)
    flags = rollback_transition_false_flags(applied.evidence)
    assert len(flags) == 24
    assert all(value is False for value in flags.values())
    # ...even though the journal really did advance.
    assert applied.evidence.transition_applied is True


def test_review_identifier_mismatch_rejected(tmp_path):
    applied = applied_context(tmp_path)
    review = _review(applied.apply_id, "ACK")
    data = review.model_dump(mode="python")
    data["reason"] = "tampered"
    with pytest.raises(ValueError):
        RollbackTransitionReview.model_validate(data)


def test_confirm_candidate_binds_the_applied_transition(tmp_path):
    applied = applied_context(tmp_path)
    review = _review(applied.apply_id, "CONFIRM")
    candidate = build_confirm_rollback_candidate(
        applied.evidence, review, now=P9B_NOW, reviews=[]
    )
    assert candidate is not None
    assert candidate.confirm_candidate_id.startswith("CRCC-")
    assert candidate.proposed_action == "CONFIRM_ROLLBACK"
    assert candidate.source_transition_id == applied.evidence.applied_transition_id
    assert candidate.confirm_review_id == review.review_id
    assert candidate.rollback_execution_allowed is False
    assert candidate.transition_applied is False
    assert candidate.executed is False


def test_confirm_candidate_tamper_rejected(tmp_path):
    applied = applied_context(tmp_path)
    review = _review(applied.apply_id, "CONFIRM")
    candidate = build_confirm_rollback_candidate(
        applied.evidence, review, now=P9B_NOW, reviews=[]
    )
    data = candidate.model_dump(mode="python")
    data["operator_name"] = "mallory"
    with pytest.raises(ValueError):
        ConfirmRollbackReviewCandidate.model_validate(data)


def test_builder_returns_none_for_blocked_apply(tmp_path):
    blocked = blocked_context(tmp_path)
    review = _review(blocked.apply_id, "CONFIRM")
    assert build_confirm_rollback_candidate(blocked.evidence, review, now=P9B_NOW, reviews=[]) is None


def test_builder_returns_none_when_disputed(tmp_path):
    applied = applied_context(tmp_path)
    confirm = _review(applied.apply_id, "CONFIRM")
    dispute = _review(applied.apply_id, "DISPUTE", operator="bob")
    assert (
        build_confirm_rollback_candidate(
            applied.evidence, confirm, now=P9B_NOW, reviews=[dispute]
        )
        is None
    )


def test_builder_returns_none_for_non_confirm_review(tmp_path):
    applied = applied_context(tmp_path)
    review = _review(applied.apply_id, "ACK")
    assert build_confirm_rollback_candidate(applied.evidence, review, now=P9B_NOW, reviews=[]) is None


def test_preflight_evidence_outcome_matches_checks(tmp_path):
    evidence = preflight_evidence(tmp_path)
    assert evidence.outcome.value == "PREFLIGHT_PASSED"
    assert evidence.preflight_id.startswith("RTPE-")
    assert evidence.transition_applied is False
    assert_preflight_persistable(evidence)


def test_preflight_outcome_tamper_rejected(tmp_path):
    evidence = preflight_evidence(tmp_path, operator="mallory")
    assert evidence.outcome.value == "PREFLIGHT_BLOCKED"
    data = evidence.model_dump(mode="python")
    data["outcome"] = "PREFLIGHT_PASSED"
    with pytest.raises(ValueError):
        RollbackTransitionPreflightEvidence.model_validate(data)


def test_lineage_chain_validation(tmp_path):
    applied = applied_context(tmp_path)
    assert_lineage_chain_valid(applied.lineage)
    assert_apply_binding_valid(applied.evidence, applied.lineage)


def test_lineage_chain_break_detected(tmp_path):
    applied = applied_context(tmp_path)
    broken = [applied.lineage[0], applied.lineage[2]]  # skip ACTIVATE_SHADOW
    with pytest.raises(RollbackTransitionPersistenceContractError) as exc:
        assert_lineage_chain_valid(broken)
    assert "CHAIN_BROKEN" in str(exc.value)


def test_binding_rejects_wrong_head(tmp_path):
    applied = applied_context(tmp_path)
    truncated = applied.lineage[:-1]  # head is SHADOW_ACTIVE, not the applied CRAT
    with pytest.raises(RollbackTransitionPersistenceContractError) as exc:
        assert_apply_binding_valid(applied.evidence, truncated)
    assert "BINDING_MISMATCH" in str(exc.value)


def test_empty_lineage_rejected(tmp_path):
    applied = applied_context(tmp_path)
    with pytest.raises(RollbackTransitionPersistenceContractError) as exc:
        assert_apply_binding_valid(applied.evidence, [])
    assert "LINEAGE_EMPTY" in str(exc.value)


def test_preflight_export_pins(tmp_path):
    payload = export_stored_preflight_json(preflight_evidence(tmp_path))
    assert payload["rollback_execution_blocked"] is True
    assert payload["transition_applied"] is False
    assert payload["rollback_executed"] is False
    assert payload["rollback_transition_preflight"]["outcome"] == "PREFLIGHT_PASSED"
