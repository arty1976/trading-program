from __future__ import annotations

import json

from backend.portfolio.kis_virtual_batch_execution_export import (
    export_batch_paper_run_json,
    render_batch_paper_run_markdown,
)
from backend.tests.p7g_fixtures import completed_run, execution_plan


def test_json_export_is_no_submit_and_secret_safe():
    exported = export_batch_paper_run_json(execution_plan(), completed_run())
    text = json.dumps(exported).lower()
    assert exported["paper_run"]["submitted"] is False
    assert exported["paper_run"]["oms_submit_attempted"] is False
    for forbidden in ("broker_order_id", "account_no", "token", "secret", "hashkey", "tr_id", "raw_payload"):
        assert forbidden not in text


def test_markdown_export_contains_redacted_boundary_evidence():
    markdown = render_batch_paper_run_markdown(execution_plan(), completed_run())
    assert "Submitted: false" in markdown
    assert "OMS submit attempted: false" in markdown
    assert "broker_order_id" not in markdown
