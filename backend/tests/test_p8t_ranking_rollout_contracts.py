from __future__ import annotations

import copy

import pytest

from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus as PS,
)
from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    CandidateRankingRolloutContractError,
    assert_ranking_rollout_gate_ready,
    assert_ranking_rollout_gate_safe,
    assert_ranking_rollout_payload_safe,
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    build_candidate_ranking_rollout_gate,
)
from backend.tests.p8t_fixtures import P8T_NOW, rollout_context


def _evidence(**config_updates):
    ctx = rollout_context(**config_updates)
    return build_candidate_ranking_rollout_gate(
        ranking_rollout_p8s_source_from_document(ctx.p8s_document),
        ranking_rollout_p8r_execution_from_document(ctx.p8r_document),
        ctx.config,
        now=P8T_NOW,
    )


def test_p8s_source_parses_reviews_and_status():
    ctx = rollout_context()
    source = ranking_rollout_p8s_source_from_document(ctx.p8s_document)
    assert source.evidence_status is PS.CANARY_REVIEW_CANDIDATE
    assert ctx.review.review_id in source.review_ids
    assert source.approved is True
    assert source.rejected is False


def test_p8s_source_missing_persistence_block_is_unsafe():
    ctx = rollout_context()
    document = copy.deepcopy(ctx.p8s_document)
    document.pop("candidate_canary_execution_persistence", None)
    with pytest.raises(CandidateRankingRolloutContractError):
        ranking_rollout_p8s_source_from_document(document)


def test_p8r_execution_parses_from_document():
    ctx = rollout_context()
    evidence = ranking_rollout_p8r_execution_from_document(ctx.p8r_document)
    assert evidence.execution_id == ctx.evidence.execution_id


def test_payload_with_true_permission_is_unsafe():
    ctx = rollout_context()
    document = copy.deepcopy(ctx.p8r_document)
    document["ranking_application_allowed"] = True
    with pytest.raises(CandidateRankingRolloutContractError):
        assert_ranking_rollout_payload_safe(document)


def test_gate_safe_accepts_valid_evidence():
    assert_ranking_rollout_gate_safe(_evidence())


def test_gate_ready_accepts_ready_and_rejects_others():
    ready = _evidence()
    assert_ranking_rollout_gate_ready(ready)
    blocked = _evidence(status=PS.CANARY_BLOCKED)
    with pytest.raises(CandidateRankingRolloutContractError, match="NOT_READY"):
        assert_ranking_rollout_gate_ready(blocked)


def test_gate_safe_detects_output_fingerprint_tamper():
    evidence = _evidence()
    tampered = evidence.model_copy(update={"output_fingerprint": "0" * 64})
    with pytest.raises(CandidateRankingRolloutContractError):
        assert_ranking_rollout_gate_safe(tampered)
