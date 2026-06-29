from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.paper_trading.report_models import (
    PaperDailyReport,
    PaperPerformanceMetrics,
)


def test_daily_report_is_typed_and_fingerprint_valid(p6d_report):
    report = p6d_report["report"]
    assert report.report_id.startswith("PDR-")
    assert report.status == "PASS"
    assert PaperDailyReport.model_validate(report.model_dump(mode="python")) == report


def test_metrics_reject_closing_equity_mismatch(p6d_report):
    payload = p6d_report["report"].metrics.model_dump(mode="python")
    payload["closing_equity_krw"] += Decimal("1")
    with pytest.raises(ValidationError, match="closing equity"):
        PaperPerformanceMetrics.model_validate(payload)


def test_metrics_reject_cost_mismatch(p6d_report):
    payload = p6d_report["report"].metrics.model_dump(mode="python")
    payload["total_cost_krw"] += Decimal("1")
    with pytest.raises(ValidationError, match="total cost"):
        PaperPerformanceMetrics.model_validate(payload)


def test_report_rejects_missing_required_reason(p6d_report):
    payload = p6d_report["report"].model_dump(mode="python")
    payload["reason_codes"] = ["P6D_DAILY_REPORT_PASS"]
    with pytest.raises(ValidationError, match="required evidence"):
        PaperDailyReport.model_validate(payload)


def test_report_rejects_output_fingerprint_tamper(p6d_report):
    payload = p6d_report["report"].model_dump(mode="python")
    payload["output_fingerprint"] = "0" * 64
    with pytest.raises(ValidationError, match="fingerprint mismatch"):
        PaperDailyReport.model_validate(payload)
