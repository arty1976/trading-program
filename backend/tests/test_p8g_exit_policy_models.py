from __future__ import annotations

from backend.portfolio.kis_virtual_exit_policy_models import (
    ExitEvaluationStatus,
    exit_evaluation_context_fingerprint,
    exit_position_snapshot_fingerprint,
    kis_virtual_exit_evaluation_fingerprint,
    versioned_exit_policy_fingerprint,
)
from backend.tests.p8g_fixtures import (
    complete_exit_policy,
    evaluate,
    evaluation_context,
    position_snapshot,
)


def test_policy_position_and_context_fingerprints_are_deterministic():
    assert versioned_exit_policy_fingerprint(complete_exit_policy()) == versioned_exit_policy_fingerprint(complete_exit_policy())
    assert exit_position_snapshot_fingerprint(position_snapshot()) == exit_position_snapshot_fingerprint(position_snapshot())
    assert exit_evaluation_context_fingerprint(evaluation_context()) == exit_evaluation_context_fingerprint(evaluation_context())


def test_hold_evidence_is_content_addressed_and_no_submit():
    evidence = evaluate()
    assert evidence.status is ExitEvaluationStatus.HOLD
    assert evidence.exit_evaluation_id == "XEV-" + evidence.output_fingerprint[:24]
    assert kis_virtual_exit_evaluation_fingerprint(evidence) == evidence.output_fingerprint
    assert evidence.order_submission_allowed is False
    assert evidence.submitted is False
