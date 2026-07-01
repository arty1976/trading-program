from __future__ import annotations

import json

from backend.portfolio.kis_virtual_paper_promotion_export import (
    export_paper_run_promotion_json,
    render_paper_run_promotion_markdown,
)
from backend.portfolio.kis_virtual_paper_promotion_gate import evaluate_paper_run_promotion
from backend.tests.p7h_fixtures import P7H_NOW, completed_source, operator_review


def test_json_export_is_secret_and_order_boundary_safe():
    plan, run = completed_source()
    reviews = [operator_review()]
    evidence = evaluate_paper_run_promotion(plan, run, reviews, now=P7H_NOW)
    exported = export_paper_run_promotion_json(evidence, reviews)
    text = json.dumps(exported).lower()
    assert exported["promotion_evidence"]["submitted"] is False
    assert exported["promotion_evidence"]["oms_submit_attempted"] is False
    for forbidden in (
        "broker_order_id",
        "account_no",
        "token",
        "secret",
        "hashkey",
        "tr_id",
        "raw_payload",
    ):
        assert forbidden not in text


def test_markdown_export_has_operator_safe_readiness():
    plan, run = completed_source()
    reviews = [operator_review()]
    evidence = evaluate_paper_run_promotion(plan, run, reviews, now=P7H_NOW)
    markdown = render_paper_run_promotion_markdown(evidence, reviews)
    assert "Readiness: **READY**" in markdown
    assert "Submitted: false" in markdown
    assert "OMS submit attempted: false" in markdown
    assert "broker_order_id" not in markdown
