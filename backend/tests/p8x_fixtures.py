"""P8X fixtures: multi-day capture requests and orchestration helpers."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.backtest.factor_scoring import FactorScoringPolicy
from backend.portfolio.factor_candidate_daily_capture_orchestrator import (
    DailyCaptureRequest,
    run_daily_capture_monitoring,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureRunMode,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow
from backend.tests.p8k_fixtures import improved_policy
from backend.tests.p8m_fixtures import factor_rows
from backend.tests.p8v_fixtures import (
    dry_run_state,
    shadow_active_state,
)


KST = ZoneInfo("Asia/Seoul")
P8X_NOW = datetime(2026, 7, 8, 9, 0, tzinfo=KST)
DAY_1 = date(2026, 7, 3)
DAY_2 = date(2026, 7, 6)
DAY_3 = date(2026, 7, 7)


def capture_policy() -> FactorScoringPolicy:
    return improved_policy()


def rows_for(as_of: date, count: int = 8) -> list[FactorInputRow]:
    return [row.model_copy(update={"as_of_date": as_of}) for row in factor_rows(count)]


def request_for(as_of: date, *, legacy_scores: dict[str, str] | None = None):
    return DailyCaptureRequest(
        as_of_date=as_of, rows=rows_for(as_of), legacy_scores=legacy_scores
    )


def engine_scores(as_of: date, count: int = 8) -> dict[str, str]:
    rows = rows_for(as_of, count)
    return {
        row.symbol: str(Decimal("0.5") + Decimal(index) * Decimal("0.01"))
        for index, row in enumerate(rows)
    }


def two_day_requests() -> dict[date, DailyCaptureRequest]:
    return {DAY_1: request_for(DAY_1), DAY_2: request_for(DAY_2)}


def run_monitoring(tmp_path, **overrides):
    defaults = dict(
        run_mode=DailyCaptureRunMode.EXECUTE,
        expected_trading_days=[DAY_1, DAY_2],
        requests=two_day_requests(),
        policy=capture_policy(),
        journal_state=shadow_active_state(),
        store_path=tmp_path / "store.jsonl",
        now=P8X_NOW,
        capture_manifest_path=tmp_path / "captures.jsonl",
        report_path=tmp_path / "reports.jsonl",
        summary_manifest_path=tmp_path / "summaries.jsonl",
    )
    defaults.update(overrides)
    return run_daily_capture_monitoring(**defaults)


__all__ = [
    "KST",
    "P8X_NOW",
    "DAY_1",
    "DAY_2",
    "DAY_3",
    "capture_policy",
    "rows_for",
    "request_for",
    "engine_scores",
    "two_day_requests",
    "run_monitoring",
    "shadow_active_state",
    "dry_run_state",
]
