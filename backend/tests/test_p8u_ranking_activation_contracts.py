from __future__ import annotations

import copy

import pytest

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    CandidateRankingActivationContractError,
    assert_ranking_activation_gate_ready,
    assert_ranking_activation_payload_safe,
    assert_ranking_activation_transition_safe,
    ranking_activation_p8t_gate_from_document,
)
from backend.tests.p8u_fixtures import (
    FULL_LIFECYCLE,
    blocked_gate,
    ready_gate,
    ready_gate_document,
    transition_chain,
)


def test_p8t_gate_parses_from_export_document():
    document = ready_gate_document()
    gate = ranking_activation_p8t_gate_from_document(document)
    assert gate.gate_id == document["candidate_ranking_rollout_gate"]["gate_id"]
    assert_ranking_activation_gate_ready(gate)


def test_gate_ready_rejects_blocked_gate():
    with pytest.raises(
        CandidateRankingActivationContractError, match="P8U_SOURCE_GATE_NOT_READY"
    ):
        assert_ranking_activation_gate_ready(blocked_gate())


def test_tampered_gate_document_rejected():
    document = copy.deepcopy(ready_gate_document())
    document["candidate_ranking_rollout_gate"]["approved_canary_day_count"] += 1
    with pytest.raises(CandidateRankingActivationContractError):
        ranking_activation_p8t_gate_from_document(document)


def test_payload_with_true_permission_is_unsafe():
    document = copy.deepcopy(ready_gate_document())
    document["candidate_selection_replacement_allowed"] = True
    with pytest.raises(
        CandidateRankingActivationContractError, match="P8U_UNSAFE_PAYLOAD"
    ):
        assert_ranking_activation_payload_safe(document)


def test_nested_true_permission_is_unsafe():
    document = copy.deepcopy(ready_gate_document())
    document["candidate_ranking_rollout_gate"]["nested"] = [
        {"adopted_ranking_authoritative": True}
    ]
    with pytest.raises(
        CandidateRankingActivationContractError, match="P8U_UNSAFE_PAYLOAD"
    ):
        assert_ranking_activation_payload_safe(document)


def test_transition_safe_accepts_valid_chain():
    for evidence in transition_chain(FULL_LIFECYCLE):
        assert_ranking_activation_transition_safe(evidence)


def test_transition_safe_detects_fingerprint_tamper():
    evidence = transition_chain(FULL_LIFECYCLE)[0]
    tampered = evidence.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateRankingActivationContractError):
        assert_ranking_activation_transition_safe(tampered)
