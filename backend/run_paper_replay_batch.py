"""P6F fixture-only multi-day paper replay CLI."""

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

from backend.db import get_db_session
from backend.paper_trading.replay_batch_models import (
    PaperReplayBatchRequest,
    PaperReplayDaySpec,
    PromotionStatus,
    ReplayDayScenario,
)
from backend.paper_trading.replay_batch_runner import PaperReplayBatchRunner


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6F multi-day paper replay promotion gate (fixture/mock only)",
    )
    parser.add_argument(
        "--dates",
        required=True,
        help="Comma-separated ordered session dates (YYYY-MM-DD), at least two",
    )
    parser.add_argument(
        "--no-trade-dates",
        default="",
        help="Comma-separated subset of --dates treated as upstream NO_TRADE",
    )
    parser.add_argument(
        "--failure-date",
        default=None,
        help="Optional one date that triggers a fixture failure and downstream block",
    )
    parser.add_argument(
        "--strategy-id",
        default="paper-e2e-v1",
    )
    parser.add_argument(
        "--starting-cash",
        type=Decimal,
        default=Decimal("100000000"),
    )
    parser.add_argument(
        "--manifest-dir",
        default="paper_replay_manifests",
    )
    return parser


def parse_request(args: argparse.Namespace) -> PaperReplayBatchRequest:
    dates = _parse_dates(args.dates)
    no_trade = set(_parse_dates(args.no_trade_dates, allow_empty=True))
    failure_date = date.fromisoformat(args.failure_date) if args.failure_date else None
    date_set = set(dates)
    if not no_trade <= date_set:
        raise ValueError("NO_TRADE_DATES_NOT_IN_BATCH")
    if failure_date is not None and failure_date not in date_set:
        raise ValueError("FAILURE_DATE_NOT_IN_BATCH")
    if failure_date is not None and failure_date in no_trade:
        raise ValueError("FAILURE_DATE_CONFLICTS_WITH_NO_TRADE")

    days: list[PaperReplayDaySpec] = []
    for session_date in dates:
        scenario = ReplayDayScenario.TRADE
        reasons: list[str] = []
        if session_date in no_trade:
            scenario = ReplayDayScenario.NO_TRADE
            reasons = ["CLI_NO_TRADE_SCENARIO"]
        elif session_date == failure_date:
            scenario = ReplayDayScenario.FAILURE
            reasons = ["CLI_FAILURE_SCENARIO"]
        days.append(
            PaperReplayDaySpec(
                session_date=session_date,
                scenario=scenario,
                reason_codes=reasons,
            )
        )
    return PaperReplayBatchRequest(
        strategy_id=args.strategy_id,
        starting_cash_krw=args.starting_cash,
        days=days,
    )


async def run_cli(args: argparse.Namespace) -> int:
    try:
        request = parse_request(args)
    except Exception as exc:
        print(
            json.dumps(
                {"status": "ERROR", "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 2

    now = datetime.combine(request.days[-1].session_date, time(17, 0), tzinfo=KST)
    try:
        async with get_db_session() as session:
            batch = await PaperReplayBatchRunner(
                db_session=session,
                manifest_dir=Path(args.manifest_dir),
            ).run(request, now=now)
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "ERROR",
                    "error": type(exc).__name__,
                    "reason": str(exc)[:300],
                },
                ensure_ascii=False,
            )
        )
        return 1

    output = {
        "status": batch.status.value,
        "batch_id": batch.batch_id,
        "promotion_decision_id": batch.promotion.decision_id,
        "promotion_target": batch.promotion.promotion_target,
        "reason_codes": batch.promotion.reason_codes,
        "scheduled_day_count": batch.metrics.scheduled_day_count,
        "trade_session_count": batch.metrics.trade_session_count,
        "no_trade_day_count": batch.metrics.no_trade_day_count,
        "failure_day_count": batch.metrics.failure_day_count,
        "skipped_day_count": batch.metrics.skipped_day_count,
        "network_calls": batch.network_calls,
        "oms_submit_attempted": batch.oms_submit_attempted,
        "live_auto_enabled": batch.promotion.live_auto_enabled,
        "kis_real_order_enabled": batch.promotion.kis_real_order_enabled,
    }
    print(json.dumps(output, ensure_ascii=False))
    return 0 if batch.status is PromotionStatus.PASS else 1


def _parse_dates(value: str, *, allow_empty: bool = False) -> list[date]:
    parts = [item.strip() for item in value.split(",") if item.strip()]
    if not parts and allow_empty:
        return []
    if len(parts) < 2 and not allow_empty:
        raise ValueError("REPLAY_BATCH_REQUIRES_AT_LEAST_TWO_DATES")
    parsed = [date.fromisoformat(item) for item in parts]
    if parsed != sorted(parsed) or len(parsed) != len(set(parsed)):
        raise ValueError("REPLAY_BATCH_DATES_MUST_BE_ORDERED_AND_UNIQUE")
    return parsed


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
