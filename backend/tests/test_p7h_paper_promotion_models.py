from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.db.base import Base
from backend.portfolio.kis_virtual_paper_promotion_gate import evaluate_paper_run_promotion
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionStatus,
)
from backend.tests.p7h_fixtures import P7H_NOW, completed_source, operator_review


def test_completed_approved_evidence_is_ready_and_safe():
    plan, run = completed_source()
    evidence = evaluate_paper_run_promotion(
        plan, run, [operator_review()], now=P7H_NOW
    )
    assert evidence.status is PaperRunPromotionStatus.READY
    assert evidence.paper_run_id == run.paper_run_id
    assert evidence.execution_plan_id == plan.execution_plan_id
    assert evidence.ledger_fingerprint == evidence.replay_fingerprint
    assert evidence.submitted is False
    assert evidence.oms_submit_attempted is False


def test_evidence_forbids_broker_and_secret_fields():
    plan, run = completed_source()
    payload = evaluate_paper_run_promotion(
        plan, run, [operator_review()], now=P7H_NOW
    ).model_dump(mode="python")
    payload["broker_order_id"] = "not-allowed"
    with pytest.raises(ValidationError):
        PaperRunPromotionEvidence.model_validate(payload)


def test_p7h_tables_registered():
    assert {
        "kis_virtual_paper_run_reviews",
        "kis_virtual_paper_run_promotion_evidence",
    } <= set(Base.metadata.tables)
