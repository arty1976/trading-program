from __future__ import annotations

from datetime import datetime

import pytest
from pydantic import ValidationError

from backend.backtest.factor_adoption_contracts import (
    FactorAdoptionContractError,
    assert_comparison_persistable,
)
from backend.backtest.factor_adoption_models import (
    AdoptionRevocation,
    FactorComparisonReview,
    FactorScoringAdoption,
    adoption_revocation_fingerprint,
    factor_adoption_fingerprint,
    factor_review_fingerprint,
)
from backend.tests.p8l_fixtures import P8L_NOW, improved_evidence


def test_review_adoption_and_revocation_ids_are_content_addressed():
    evidence = improved_evidence()
    review_payload = {
        "comparison_id": evidence.comparison_id,
        "operator_name": "alice",
        "decision": "APPROVED",
        "reason": "verified",
        "reviewed_at": P8L_NOW,
    }
    review = FactorComparisonReview(
        review_id="FSCR-" + factor_review_fingerprint(review_payload)[:24],
        **review_payload,
    )
    adoption_payload = {
        "comparison_id": evidence.comparison_id,
        "policy_version": evidence.improved_policy.policy_version,
        "policy_fingerprint": evidence.improved_policy_fingerprint,
        "policy": evidence.improved_policy,
        "operator_name": "alice",
        "reason": "adopt approved policy",
        "adopted_at": P8L_NOW,
    }
    adoption = FactorScoringAdoption(
        adoption_id="FSA-" + factor_adoption_fingerprint(adoption_payload)[:24],
        **adoption_payload,
    )
    revocation_payload = {
        "adoption_id": adoption.adoption_id,
        "operator_name": "alice",
        "reason": "retire policy",
        "revoked_at": P8L_NOW,
    }
    revocation = AdoptionRevocation(
        revocation_id="FSAK-" + adoption_revocation_fingerprint(revocation_payload)[:24],
        **revocation_payload,
    )
    assert review.review_id.startswith("FSCR-")
    assert adoption.adoption_id.startswith("FSA-")
    assert revocation.revocation_id.startswith("FSAK-")


def test_event_timestamps_must_be_timezone_aware():
    evidence = improved_evidence()
    with pytest.raises(ValidationError, match="timezone-aware"):
        FactorComparisonReview(
            review_id="FSCR-" + "0" * 24,
            comparison_id=evidence.comparison_id,
            operator_name="alice",
            decision="APPROVED",
            reason="verified",
            reviewed_at=datetime(2026, 7, 3, 12, 0),
        )


def test_true_no_submit_flag_is_rejected():
    unsafe = improved_evidence().model_copy(update={"submitted": True})
    with pytest.raises(FactorAdoptionContractError, match="P8L_COMPARISON_UNSAFE"):
        assert_comparison_persistable(unsafe)


def test_adoption_policy_fingerprint_is_revalidated():
    evidence = improved_evidence()
    payload = {
        "comparison_id": evidence.comparison_id,
        "policy_version": evidence.improved_policy.policy_version,
        "policy_fingerprint": "f" * 64,
        "policy": evidence.improved_policy,
        "operator_name": "alice",
        "reason": "adopt",
        "adopted_at": P8L_NOW,
    }
    with pytest.raises(ValidationError, match="policy fingerprint mismatch"):
        FactorScoringAdoption(
            adoption_id="FSA-" + factor_adoption_fingerprint(payload)[:24],
            **payload,
        )
