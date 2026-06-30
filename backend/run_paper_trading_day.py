"""P6E Paper Trading Day CLI.

Runs a fixture/mock-based paper trading day session end-to-end:
  P5J dry-run manifest → P6A ledger/fill → P6B reconciliation →
  P6C persistence → P6D daily report → P6E session manifest

Usage:
    python backend/run_paper_trading_day.py \\
        --date 2026-01-15 \\
        --strategy-id paper_momentum_v1 \\
        --starting-cash 100000000 \\
        --p5j-run-id AUTO \\
        [--manifest-dir paper_manifests]

Exit codes:
    0  All stages PASS
    1  One or more stages WARN (with --strict) or FAIL
    2  Input validation error
    3  Unexpected runtime error

Network calls: 0  |  OMS submit: never  |  Broker identifiers: not stored
LIVE_AUTO_ENABLED: false  |  KIS_REAL_ORDER_ENABLED: false
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.logging_utils import get_logger

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")


def _build_p5j_manifest_and_intents(
    p5j_run_id: str,
    *,
    session_date: date = date(2026, 6, 22),
    strategy_id: str = "paper-e2e-v1",
    now: datetime | None = None,
):
    """Build P5J manifest and preflight-based order intents using fixture dry run."""
    from backend.trading.paper_e2e_models import PaperE2ERunRequest
    from backend.trading.paper_e2e_runner import run_paper_e2e_dry_run

    session_now = now or datetime.combine(session_date, time(16, 30), tzinfo=KST)
    result = run_paper_e2e_dry_run(
        PaperE2ERunRequest(
            as_of_date=session_date,
            now=session_now,
            strategy_id=strategy_id,
        )
    )
    manifest = result.manifest
    expected_run_id = p5j_run_id.strip()
    if expected_run_id.upper() != "AUTO" and expected_run_id != manifest.run_id:
        raise ValueError(
            f"P5J_RUN_ID_MISMATCH:expected={expected_run_id}:actual={manifest.run_id}"
        )
    preflight = result.redacted_preflight
    intents = [{"symbol": preflight.symbol, "preflight": preflight}]
    return manifest, intents


def _build_fixture_market_snapshots(
    session_date: date,
    now: datetime,
    symbol: str = "005930",
) -> list[object]:
    """Build fixture market snapshots for a given symbol."""
    from backend.data.fixture_providers import DeterministicFixtureProvider
    from backend.data.simulated_market_feed import SimulatedMarketFeed

    provider = DeterministicFixtureProvider(symbol=symbol)
    ohlcv = provider.provide_ohlcv_record(as_of_date=session_date)
    snapshot = SimulatedMarketFeed().create_snapshot_from_ohlcv(
        symbol=symbol,
        as_of_date=session_date,
        ohlcv_record=ohlcv,
        available_quantity=1000,
        observed_at=now,
    )
    return [snapshot]



async def _run_session(args: argparse.Namespace) -> int:
    """Core async runner — wires fixture inputs to the orchestrator."""
    from backend.paper_trading.session_orchestrator import PaperTradingDayOrchestrator
    from backend.paper_trading.session_orchestrator_contracts import (
        assert_day_session_manifest_pass,
        validate_orchestrator_inputs,
        PaperSessionOrchestratorContractError,
    )
    from backend.paper_trading.session_orchestrator_manifest import (
        write_orchestrator_manifest,
    )
    from backend.paper_trading.session_orchestrator_models import PaperDaySessionInput
    from backend.db import get_db_session

    try:
        session_date = date.fromisoformat(args.date)
    except ValueError as exc:
        print(
            json.dumps(
                {"status": "ERROR", "reason": f"INVALID_SESSION_DATE:{exc}"},
                ensure_ascii=False,
            )
        )
        return 2
    now = datetime.combine(session_date, time(16, 30), tzinfo=KST)

    # ── Input validation ──────────────────────────────
    try:
        validate_orchestrator_inputs(
            p5j_run_id=args.p5j_run_id,
            strategy_id=args.strategy_id,
            starting_cash_krw=args.starting_cash,
        )
    except PaperSessionOrchestratorContractError as exc:
        print(json.dumps({"status": "ERROR", "reason": str(exc)}, ensure_ascii=False))
        return 2

    # ── Build fixture inputs ──────────────────────────
    try:
        p5j_manifest, order_intents = _build_p5j_manifest_and_intents(
            args.p5j_run_id,
            session_date=session_date,
            strategy_id=args.strategy_id,
            now=now,
        )
    except ValueError as exc:
        print(json.dumps({"status": "ERROR", "reason": str(exc)}, ensure_ascii=False))
        return 2
    preflight_symbol = order_intents[0]["symbol"] if order_intents else "005930"
    market_snapshots = _build_fixture_market_snapshots(session_date, now, symbol=preflight_symbol)

    session_input = PaperDaySessionInput(
        session_date=session_date,
        strategy_id=args.strategy_id,
        starting_cash_krw=Decimal(str(args.starting_cash)),
        p5j_run_id=p5j_manifest.run_id,
    )

    manifest_dir = Path(args.manifest_dir)

    # ── Run orchestrator ──────────────────────────────
    try:
        async with get_db_session() as db_session:
            orchestrator = PaperTradingDayOrchestrator(
                db_session=db_session,
                manifest_dir=manifest_dir,
            )
            day_manifest = await orchestrator.run_day(
                session_input=session_input,
                p5j_manifest=p5j_manifest,
                market_snapshots=market_snapshots,
                order_intents=order_intents,
                now=now,
            )

        # ── Contract check ────────────────────────────
        assert_day_session_manifest_pass(day_manifest)

        # ── Write orchestrator manifest ───────────────
        write_orchestrator_manifest(
            manifest_dir / "orchestrator_manifest.jsonl",
            day_manifest,
            now=now,
        )

        result = {
            "status": "PASS",
            "paper_session_id": day_manifest.paper_session_id,
            "manifest_id": day_manifest.manifest_id,
            "report_id": day_manifest.report_id,
            "session_date": day_manifest.session_date.isoformat(),
            "p5j_run_id": day_manifest.p5j_run_id,
            "network_calls": 0,
            "oms_submit_attempted": False,
            "stages": [
                {"stage": s.stage, "status": s.status}
                for s in day_manifest.stages
            ],
        }
        print(json.dumps(result, ensure_ascii=False))
        logger.info(
            "P6E paper trading day session complete",
            extra={
                "paper_session_id": day_manifest.paper_session_id,
                "report_id": day_manifest.report_id,
            },
        )
        return 0

    except Exception as exc:
        err_type = type(exc).__name__
        print(
            json.dumps(
                {"status": "FAIL", "error": err_type, "detail": str(exc)[:400]},
                ensure_ascii=False,
            )
        )
        logger.error("P6E paper trading day session failed: %s: %s", err_type, exc)
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="P6E Paper Trading Day Session CLI (fixture/mock, no real orders)",
    )
    parser.add_argument(
        "--date",
        required=True,
        help="Session date in YYYY-MM-DD format (e.g. 2026-01-15)",
    )
    parser.add_argument(
        "--strategy-id",
        dest="strategy_id",
        default="paper_momentum_v1",
        help="Strategy identifier (default: paper_momentum_v1)",
    )
    parser.add_argument(
        "--starting-cash",
        dest="starting_cash",
        type=int,
        default=100_000_000,
        help="Starting cash in KRW (default: 100000000)",
    )
    parser.add_argument(
        "--p5j-run-id",
        dest="p5j_run_id",
        default="AUTO",
        help=(
            "Expected P5J dry-run ID, or AUTO to bind the generated fixture run "
            "(default: AUTO)"
        ),
    )
    parser.add_argument(
        "--manifest-dir",
        dest="manifest_dir",
        default="paper_manifests",
        help="Directory for manifest JSONL files (default: paper_manifests)",
    )

    args = parser.parse_args()
    exit_code = asyncio.run(_run_session(args))
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
