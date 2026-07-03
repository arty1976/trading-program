from __future__ import annotations

from decimal import Decimal

import pytest

from backend.portfolio.factor_candidate_shadow_models import CandidateShadowMetric
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceReceipt,
    CandidateShadowPersistenceStatus,
    CandidateShadowReview,
    CandidateShadowReviewDecision,
    SymbolMovement,
    candidate_shadow_review_fingerprint,
    classify_movement,
    shadow_row_columns,
    shadow_row_fingerprint,
    shadow_validation_columns,
    sector_shift_columns,
    sector_shift_fingerprint,
)
from backend.portfolio.factor_candidate_shadow_runner import (
    run_p5c_candidate_shadow_validation,
)
from backend.portfolio.factor_engine_validation_models import (
    FactorEngineValidationStatus,
)
from backend.tests.p8n_fixtures import P8M_NOW, hook_config, p5c_candidates, sector_map


def _metric(
    legacy_rank: int, adopted_rank: int | None = None, rank_delta: int | None = None
) -> CandidateShadowMetric:
    payload = {
        "symbol": "100000",
        "legacy_score": Decimal("0.5"),
        "legacy_rank": legacy_rank,
        "missing_factor_count": 0,
    }
    if adopted_rank is not None:
        payload["adopted_score"] = Decimal("0.6")
        payload["adopted_rank"] = adopted_rank
        payload["score_delta"] = Decimal("0.1")
        payload["rank_delta"] = rank_delta if rank_delta is not None else adopted_rank - legacy_rank
    return CandidateShadowMetric.model_validate(payload)


def test_classify_movement_promoted():
    assert classify_movement(_metric(2, 1, -1), top_n=3) == SymbolMovement.PROMOTED


def test_classify_movement_demoted():
    assert classify_movement(_metric(1, 2, 1), top_n=3) == SymbolMovement.DEMOTED


def test_classify_movement_unchanged():
    assert classify_movement(_metric(2, 2, 0), top_n=3) == SymbolMovement.UNCHANGED


def test_classify_movement_new_top_n():
    assert classify_movement(_metric(5, 2, -3), top_n=4) == SymbolMovement.NEW_TOP_N


def test_classify_movement_dropped_from_top_n():
    assert classify_movement(_metric(2, 5, 3), top_n=4) == SymbolMovement.DROPPED_FROM_TOP_N


def test_classify_movement_unknown_when_no_adopted():
    assert classify_movement(_metric(2), top_n=3) == SymbolMovement.UNKNOWN


def test_shadow_row_fingerprint_deterministic():
    m = _metric(3, 1, -2)
    fp1 = shadow_row_fingerprint(m, top_n=5)
    fp2 = shadow_row_fingerprint(m, top_n=5)
    assert fp1 == fp2
    assert len(fp1) == 64


def test_shadow_row_columns_include_movement():
    m = _metric(5, 2, -3)
    cols = shadow_row_columns(m, top_n=4)
    assert cols["movement"] == "NEW_TOP_N"
    assert cols["legacy_in_top_n"] is False
    assert cols["adopted_in_top_n"] is True


def test_sector_shift_fingerprint_deterministic():
    fp1 = sector_shift_fingerprint("TECH", 3, 2)
    fp2 = sector_shift_fingerprint("TECH", 3, 2)
    assert fp1 == fp2


def test_sector_shift_columns():
    cols = sector_shift_columns("TECH", 3, 1)
    assert cols["count_delta"] == -2
    assert cols["shift_fingerprint"]


@pytest.mark.asyncio
async def test_shadow_validation_columns_from_validated(p8m_database):
    from backend.tests.p8o_fixtures import shadow_validated_evidence

    async with p8m_database["factory"]() as session:
        evidence = await shadow_validated_evidence(session)
    cols = shadow_validation_columns(evidence)
    assert cols["status"] == "SHADOW_VALIDATED"
    assert cols["candidate_count"] == evidence.candidate_count
    assert cols["top_n_overlap_count"] == evidence.top_n_overlap
    assert cols["top_n_overlap_ratio"] is not None


@pytest.mark.asyncio
async def test_shadow_validation_columns_from_legacy():
    from backend.tests.p8o_fixtures import legacy_used_evidence

    evidence = await legacy_used_evidence()
    cols = shadow_validation_columns(evidence)
    assert cols["status"] == "LEGACY_USED"
    assert cols["changed_symbol_count"] is None
    assert cols["top_n_overlap_count"] is None


def test_review_model_validates_fingerprint():
    payload = {
        "shadow_validation_id": "test-id",
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "ok",
        "reviewed_at": P8M_NOW,
    }
    review_id = "CSRR-" + candidate_shadow_review_fingerprint(payload)[:24]
    review = CandidateShadowReview(review_id=review_id, **payload)
    assert review.decision is CandidateShadowReviewDecision.APPROVED


def test_review_model_rejects_wrong_fingerprint():
    payload = {
        "shadow_validation_id": "test-id",
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "ok",
        "reviewed_at": P8M_NOW,
    }
    with pytest.raises(Exception, match="mismatch"):
        CandidateShadowReview(review_id="CSRR-000000000000000000000000", **payload)


def test_persistence_status_values():
    assert CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE.value == "ROLLOUT_REVIEW_CANDIDATE"
    assert CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED.value == "ROLLOUT_BLOCKED"
    assert CandidateShadowPersistenceStatus.REVIEW_ONLY.value == "REVIEW_ONLY"
    assert CandidateShadowPersistenceStatus.NOT_READY.value == "NOT_READY"
    assert CandidateShadowPersistenceStatus.FAIL.value == "FAIL"
