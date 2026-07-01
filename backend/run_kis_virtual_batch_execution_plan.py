"""P7F CLI: build a deterministic execution plan from a P7E READY batch.

Only a READY ``StoredVirtualOrderBatch`` is planned; everything else is
fail-closed.  Nothing is submitted and no order/hashkey/signing/cash-order/OMS
endpoint is contacted.  Output is secret-safe / order-field-safe.
"""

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

from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    StoredVirtualOrderBatch,
)
from backend.portfolio.kis_virtual_batch_execution_contracts import (
    VirtualOrderBatchExecutionContractError,
    export_execution_plan_json,
    render_execution_plan_markdown,
)
from backend.portfolio.kis_virtual_batch_execution_manifest import (
    VirtualOrderBatchExecutionManifestError,
    write_execution_plan_manifest,
)
from backend.portfolio.kis_virtual_batch_execution_models import ExecutionRollbackPolicy
from backend.portfolio.kis_virtual_batch_execution_planner import (
    VirtualOrderBatchExecutionPlanError,
    build_batch_execution_plan,
)


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7F virtual batch execution plan / paper session gate",
    )
    parser.add_argument("--batch-id", default=None)
    parser.add_argument("--batch-evidence-json", default=None)
    parser.add_argument("--paper-session-id", default=None)
    parser.add_argument(
        "--rollback-policy",
        default="all_or_none",
        choices=["all_or_none", "best_effort"],
    )
    parser.add_argument(
        "--manifest-path",
        default="kis_virtual_execution_plan_evidence/kis_virtual_batch_execution_manifest.jsonl",
    )
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--output-md", default=None)
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


async def run_cli(args: argparse.Namespace) -> int:
    if not args.batch_evidence_json:
        _emit({"status": "ERROR", "reason": "MISSING_BATCH_EVIDENCE_JSON"})
        return 3
    try:
        stored = StoredVirtualOrderBatch.model_validate(
            json.loads(Path(args.batch_evidence_json).read_text(encoding="utf-8"))
        )
        rollback_policy = ExecutionRollbackPolicy(args.rollback_policy.upper())
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    if args.batch_id and stored.batch.batch_id != args.batch_id:
        _emit({"status": "ERROR", "reason": "BATCH_ID_MISMATCH"})
        return 3

    now = datetime.now(KST)
    try:
        plan = build_batch_execution_plan(
            stored,
            paper_session_id=args.paper_session_id,
            rollback_policy=rollback_policy,
            now=now,
        )
    except VirtualOrderBatchExecutionPlanError as exc:
        _emit({"status": "NOT_ELIGIBLE", "error": "PlanError", "reason": str(exc)[:300]})
        return 1

    try:
        write_execution_plan_manifest(Path(args.manifest_path), plan)
        if args.output_json:
            path = Path(args.output_json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(export_execution_plan_json(plan), ensure_ascii=False),
                encoding="utf-8",
                newline="\n",
            )
        if args.output_md:
            path = Path(args.output_md)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_execution_plan_markdown(plan), encoding="utf-8", newline="\n")
    except (VirtualOrderBatchExecutionContractError, VirtualOrderBatchExecutionManifestError) as exc:
        _emit({"status": "ERROR", "error": "UnsafeEvidence", "reason": str(exc)[:300]})
        return 4
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    _emit(
        {
            "status": "PLAN_CREATED",
            "execution_plan_id": plan.execution_plan_id,
            "batch_id": plan.batch_id,
            "paper_session_id": plan.paper_session_id,
            "item_count": plan.item_count,
            "rollback_policy": plan.rollback_policy.value,
            "ordered_sides": [item.side for item in plan.ordered_items],
            "submitted": plan.submitted,
            "order_endpoint_called": plan.order_endpoint_called,
            "signing_endpoint_called": plan.signing_endpoint_called,
            "cash_order_endpoint_called": plan.cash_order_endpoint_called,
            "oms_submit_attempted": plan.oms_submit_attempted,
            "live_auto_enabled": plan.live_auto_enabled,
            "kis_real_order_enabled": plan.kis_real_order_enabled,
        }
    )
    return 0


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
