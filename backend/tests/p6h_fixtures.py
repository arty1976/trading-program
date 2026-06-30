"""Deterministic builders shared by P6H unit tests."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import EvidenceWarning
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.tests.p6f_fixtures import build_batch, no_trade_day, pass_day


KST = ZoneInfo("Asia/Seoul")
NOW = datetime(2026, 6, 30, 17, 0, tzinfo=KST)
AS_OF = date(2026, 6, 30)


def ready_decision(warnings: list[EvidenceWarning] | None = None):
    batch = build_batch(
        [
            pass_day(date(2026, 6, 22)),
            no_trade_day(date(2026, 6, 23)),
            pass_day(date(2026, 6, 24)),
        ]
    )
    pack = build_promotion_evidence_pack(batch, now=NOW, warnings=warnings)
    return evaluate_virtual_readiness(pack, now=NOW)


def review_decision():
    return ready_decision(warnings=[EvidenceWarning(code="manual_review")])


def kis_readout(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "environment": "virtual",
        "as_of_date": AS_OF.isoformat(),
        "observed_at": NOW.isoformat(),
        "cash": {
            "available_cash_krw": "40000000",
            "settled_cash_krw": "40000000",
            "total_cash_krw": "40000000",
            "total_equity_krw": "100000000",
        },
        "positions": [
            {
                "symbol": "005930",
                "name": "Samsung Electronics",
                "held_shares": 100,
                "market_value_krw": "12000000",
                "sector": "TECH",
                "theme": "AI",
            }
        ],
        "pending_orders": [],
        "source_query_fingerprint": "a" * 64,
        "network_calls": 0,
    }
    base.update(overrides)
    return base
