"""P7G CLI for durable execution-plan recording and deterministic paper runs."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.kis_virtual_batch_execution_export import (
    export_batch_paper_run_json,
    render_batch_paper_run_markdown,
)
from backend.portfolio.kis_virtual_batch_execution_models import (
    KisVirtualBatchExecutionPlan,
)
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperFillMode,
    BatchPaperRunStatus,
)
from backend.portfolio.kis_virtual_batch_execution_repository import (
    VirtualBatchExecutionRepository,
)
from backend.portfolio.kis_virtual_batch_paper_runner import (
    run_virtual_batch_paper_plan,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7G no-submit virtual batch execution-plan paper runner"
    )
    parser.add_argument("--plan-json", required=True)
    parser.add_argument("--paper-session-id")
    parser.add_argument(
        "--fill-mode",
        choices=[mode.value.lower() for mode in BatchPaperFillMode],
        default="full",
    )
    parser.add_argument("--failure-index", type=int)
    parser.add_argument("--record-to-db", action="store_true")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_plan(path: str) -> KisVirtualBatchExecutionPlan:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_virtual_order_safe(document)
    payload = document.get("kis_virtual_batch_execution_plan", document)
    return KisVirtualBatchExecutionPlan.model_validate(payload)


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "forbidden", "secret")):
        return 4
    if any(marker in message for marker in ("mismatch", "conflict", "not_created")):
        return 1
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        plan = _load_plan(args.plan_json)
        if args.paper_session_id and args.paper_session_id != plan.paper_session_id:
            raise ValueError("P7G_PAPER_SESSION_MISMATCH")
        run = run_virtual_batch_paper_plan(
            plan,
            fill_mode=BatchPaperFillMode(args.fill_mode.upper()),
            failure_index=args.failure_index,
            now=now,
        )
        if args.record_to_db:
            async with get_db_session() as session:
                repository = VirtualBatchExecutionRepository(session)
                receipt = await repository.record_plan(plan, now=now)
                run_stored = await repository.record_run(run, now=now)
                await session.commit()
        else:
            receipt = None
            run_stored = False

        bundle = export_batch_paper_run_json(plan, run)
        if args.output_json:
            Path(args.output_json).write_text(
                json.dumps(bundle, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            Path(args.output_md).write_text(
                render_batch_paper_run_markdown(plan, run), encoding="utf-8"
            )
        summary = {
            "status": run.status.value,
            "execution_plan_id": plan.execution_plan_id,
            "paper_run_id": run.paper_run_id,
            "paper_session_id": run.paper_session_id,
            "executed_count": run.executed_count,
            "failed_count": run.failed_count,
            "skipped_count": run.skipped_count,
            "recorded": args.record_to_db,
            "plan_stored": bool(receipt and receipt.stored),
            "plan_idempotent": bool(receipt and receipt.idempotent),
            "run_stored": run_stored,
            "submitted": False,
            "order_endpoint_called": False,
            "signing_endpoint_called": False,
            "cash_order_endpoint_called": False,
            "oms_submit_attempted": False,
            "live_auto_enabled": False,
            "kis_real_order_enabled": False,
        }
        _emit(summary)
        return 0 if run.status is BatchPaperRunStatus.COMPLETED else 1
    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _classify_error(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
