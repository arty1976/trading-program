"""P7C CLI for persistence, review, status, and safe audit export."""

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
from backend.portfolio.kis_virtual_order_simulation_export import (
    export_simulation_review_json,
    render_simulation_review_markdown,
)
from backend.portfolio.kis_virtual_order_simulation_models import (
    KisVirtualOrderSimulationResult,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    evaluate_simulation_review_readiness,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    SimulationReviewReadiness,
)
from backend.portfolio.kis_virtual_order_simulation_repository import (
    VirtualOrderSimulationRepository,
)
from backend.portfolio.kis_virtual_order_simulation_review import (
    submit_simulation_review,
    summarize_simulation_reviews,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    SimulationReviewReadiness.READY: 0,
    SimulationReviewReadiness.REJECTED: 1,
    SimulationReviewReadiness.RECONCILIATION_FAILED: 1,
    SimulationReviewReadiness.MISSING_REVIEW: 2,
    SimulationReviewReadiness.UNSAFE: 4,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7C KIS virtual-order simulation reconciliation/review"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--record-simulation", "--record", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--review", action="store_true")
    group.add_argument("--export", action="store_true")
    parser.add_argument("--simulation-result-json")
    parser.add_argument("--simulation-result-id")
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(args: argparse.Namespace, payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _fail(args: argparse.Namespace, exc: Exception) -> int:
    message = str(exc)
    code = 4 if "UNSAFE" in message or "FORBIDDEN" in message else 3
    if "MISMATCH" in message or "CONFLICT" in message or "NOT_READY" in message:
        code = 1
    _emit(
        args,
        {"status": "ERROR", "error": type(exc).__name__, "reason": message[:300]},
    )
    return code


def _load_result(path: str) -> KisVirtualOrderSimulationResult:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    payload = doc.get("kis_virtual_order_simulation", doc)
    return KisVirtualOrderSimulationResult.model_validate(payload)


async def _load_stored(simulation_result_id: str):
    async with get_db_session() as session:
        return await VirtualOrderSimulationRepository(session).get_simulation(
            simulation_result_id
        )


async def run_cli(args: argparse.Namespace) -> int:
    try:
        if args.record_simulation:
            if not args.simulation_result_json:
                raise ValueError("MISSING_SIMULATION_RESULT_JSON")
            result = _load_result(args.simulation_result_json)
            async with get_db_session() as session:
                receipt = await VirtualOrderSimulationRepository(
                    session
                ).record_simulation(result, now=datetime.now(KST))
                await session.commit()
            _emit(
                args,
                {
                    "status": "OK",
                    "simulation_result_id": receipt.simulation_result_id,
                    "reconciliation_id": receipt.reconciliation_id,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "submitted": False,
                    "oms_submit_attempted": False,
                },
            )
            return 0

        if not args.simulation_result_id:
            raise ValueError("MISSING_SIMULATION_RESULT_ID")

        if args.review:
            if not args.decision:
                raise ValueError("MISSING_DECISION")
            async with get_db_session() as session:
                review = await submit_simulation_review(
                    VirtualOrderSimulationRepository(session),
                    simulation_result_id=args.simulation_result_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=datetime.now(KST),
                )
                await session.commit()
            _emit(
                args,
                {
                    "status": "OK",
                    "review_id": review.review_id,
                    "simulation_result_id": review.simulation_result_id,
                    "decision": review.decision.value,
                },
            )
            return 0 if review.decision.value == "APPROVED" else 1

        stored = await _load_stored(args.simulation_result_id)
        if stored is None:
            raise ValueError("SIMULATION_RESULT_NOT_FOUND")
        if args.status:
            outcome = evaluate_simulation_review_readiness(stored)
            _emit(
                args,
                {
                    "status": "OK",
                    "simulation_result_id": args.simulation_result_id,
                    **summarize_simulation_reviews(stored),
                    "submitted": False,
                    "oms_submit_attempted": False,
                },
            )
            return _EXIT[outcome]
        if args.export:
            if args.format == "md":
                content = render_simulation_review_markdown(stored)
            else:
                content = json.dumps(
                    export_simulation_review_json(stored), ensure_ascii=False
                )
            if args.output:
                Path(args.output).write_text(content + "\n", encoding="utf-8")
            else:
                print(content)
            return 0
    except Exception as exc:
        return _fail(args, exc)
    return 3


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
