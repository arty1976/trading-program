"""Deterministic builders shared by P6I unit tests."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from backend.paper_trading.promotion_evidence_builder import (
    build_promotion_evidence_pack,
)
from backend.paper_trading.promotion_evidence_models import EvidenceWarning
from backend.paper_trading.virtual_readiness_gate import evaluate_virtual_readiness
from backend.portfolio.kis_virtual_readonly_smoke import run_kis_virtual_readonly_smoke
from backend.portfolio.kis_virtual_state_adapter import KisVirtualPortfolioStateAdapter
from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadonlySmokeResult,
    kis_virtual_readonly_result_fingerprint,
)
from backend.portfolio.models import PortfolioStateSnapshot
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


def build_snapshot(readout: dict[str, Any] | None = None) -> PortfolioStateSnapshot:
    return KisVirtualPortfolioStateAdapter().to_portfolio_state(
        readout or kis_readout(), as_of_date=AS_OF, now=NOW
    )


def _run_fixture_smoke(readout, decision) -> KisVirtualReadonlySmokeResult:
    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=decision,
            now=NOW,
            as_of_date=AS_OF,
            fixture_readout=readout,
        )
    )


# Computed once at import (outside any running loop) so it can be reused safely
# inside async tests without calling asyncio.run() within a live event loop.
_DEFAULT_SMOKE_RESULT = _run_fixture_smoke(kis_readout(), ready_decision())


def fixture_smoke_result(
    readout: dict[str, Any] | None = None,
    decision=None,
) -> KisVirtualReadonlySmokeResult:
    if readout is None and decision is None:
        return _DEFAULT_SMOKE_RESULT
    return _run_fixture_smoke(readout or kis_readout(), decision or ready_decision())


def real_smoke_result() -> KisVirtualReadonlySmokeResult:
    class _Source:
        environment = "virtual"

        async def read_positions(self):
            return [{"symbol": "005930", "held_shares": 10}]

        async def read_open_orders(self):
            return []

    return asyncio.run(
        run_kis_virtual_readonly_smoke(
            readiness=ready_decision(),
            now=NOW,
            as_of_date=AS_OF,
            query_source=_Source(),
            confirm_real_smoke=True,
        )
    )


def mint_real_result(*, network_calls: int) -> KisVirtualReadonlySmokeResult:
    """Build a valid REAL smoke result with an arbitrary network_calls count."""
    decision = ready_decision()
    payload = {
        "environment": "virtual",
        "mode": "REAL",
        "status": "PASS",
        "readiness_pack_id": decision.pack_id,
        "readiness_decision_id": decision.decision_id,
        "as_of_date": AS_OF.isoformat(),
        "cash_present": False,
        "position_count": 1,
        "pending_order_count": 0,
        "portfolio_state_status": None,
        "portfolio_state_fingerprint": None,
        "source_query_fingerprint": "b" * 64,
        "reason_codes": ["KIS_VIRTUAL_READONLY_PASS"],
        "network_calls": network_calls,
        "oms_submit_attempted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = kis_virtual_readonly_result_fingerprint(payload)
    return KisVirtualReadonlySmokeResult(
        result_id="KVS-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        checked_at=NOW,
        portfolio_state_status=None,
        **{k: v for k, v in payload.items() if k != "portfolio_state_status"},
    )
