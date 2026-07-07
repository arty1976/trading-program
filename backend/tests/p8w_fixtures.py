"""P8W fixtures: cross-section rows, adopted policy, and capture helpers."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from backend.backtest.factor_scoring import (
    FactorScoringPolicy,
    factor_scoring_policy_fingerprint,
)
from backend.portfolio.factor_candidate_dualwrite_capture_runner import (
    capture_p5c_dualwrite,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow
from backend.tests.p8k_fixtures import improved_policy
from backend.tests.p8m_fixtures import factor_rows
from backend.tests.p8v_fixtures import (
    dry_run_state,
    shadow_active_state,
    write_shadow_active_journal,
)


KST = ZoneInfo("Asia/Seoul")
P8W_NOW = datetime(2026, 7, 7, 17, 0, tzinfo=KST)
P8W_AS_OF = date(2026, 7, 3)  # matches p8m_fixtures.factor_rows


def capture_rows(count: int = 8) -> list[FactorInputRow]:
    return factor_rows(count=count)


def capture_policy() -> FactorScoringPolicy:
    return improved_policy()


def capture_policy_fingerprint() -> str:
    return factor_scoring_policy_fingerprint(capture_policy())


def engine_legacy_scores(rows: list[FactorInputRow]) -> dict[str, Decimal]:
    """Deterministic stand-in for actual P5C engine composite output."""
    return {
        row.symbol: Decimal("0.5") + Decimal(index) * Decimal("0.01")
        for index, row in enumerate(rows)
    }


def run_capture(tmp_path, **overrides):
    defaults = dict(
        as_of_date=P8W_AS_OF,
        rows=capture_rows(),
        policy=capture_policy(),
        journal_state=shadow_active_state(),
        store_path=tmp_path / "store.jsonl",
        now=P8W_NOW,
        report_path=tmp_path / "reports.jsonl",
    )
    defaults.update(overrides)
    return capture_p5c_dualwrite(**defaults)


__all__ = [
    "KST",
    "P8W_NOW",
    "P8W_AS_OF",
    "capture_rows",
    "capture_policy",
    "capture_policy_fingerprint",
    "engine_legacy_scores",
    "run_capture",
    "shadow_active_state",
    "dry_run_state",
    "write_shadow_active_journal",
]
