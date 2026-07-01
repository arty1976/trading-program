"""P7E CLI for durable batch record/review/status/export/replay audit."""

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
from backend.portfolio.kis_virtual_order_batch_export import (
    export_persisted_batch_json,
    render_persisted_batch_markdown,
)
from backend.portfolio.kis_virtual_order_batch_models import VirtualOrderBatch
from backend.portfolio.kis_virtual_order_batch_persistence_contracts import (
    evaluate_persisted_batch_readiness,
)
from backend.portfolio.kis_virtual_order_batch_persistence_models import (
    BatchPersistenceReadiness,
)
from backend.portfolio.kis_virtual_order_batch_repository import (
    VirtualOrderBatchRepository,
)
from backend.portfolio.kis_virtual_order_batch_review import (
    submit_batch_review,
    summarize_batch_reviews,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    BatchPersistenceReadiness.READY: 0,
    BatchPersistenceReadiness.REVIEW_ONLY: 2,
    BatchPersistenceReadiness.NOT_READY: 2,
    BatchPersistenceReadiness.FAIL: 1,
    BatchPersistenceReadiness.UNSAFE: 4,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7E virtual-order batch persistence/review audit"
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--record-batch", "--record", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--review", action="store_true")
    group.add_argument("--export", action="store_true")
    group.add_argument("--replay-audit", action="store_true")
    parser.add_argument("--batch-json")
    parser.add_argument("--batch-id")
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_batch(path: str) -> VirtualOrderBatch:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_virtual_order_safe(document)
    payload = document.get("kis_virtual_order_batch", document)
    return VirtualOrderBatch.model_validate(payload)


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if "unsafe" in message or "forbidden" in message or "secret" in message:
        return 4
    if "mismatch" in message or "conflict" in message or "not_ready" in message:
        return 1
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        if args.record_batch:
            if not args.batch_json:
                raise ValueError("MISSING_BATCH_JSON")
            batch = _load_batch(args.batch_json)
            async with get_db_session() as session:
                receipt = await VirtualOrderBatchRepository(session).record_batch(
                    batch, now=now
                )
                await session.commit()
            _emit(
                {
                    "status": "OK",
                    "batch_id": receipt.batch_id,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "item_count": receipt.item_count,
                    "submitted": False,
                    "oms_submit_attempted": False,
                }
            )
            return 0

        if not args.batch_id:
            raise ValueError("MISSING_BATCH_ID")

        if args.review:
            if not args.decision:
                raise ValueError("MISSING_DECISION")
            async with get_db_session() as session:
                review = await submit_batch_review(
                    VirtualOrderBatchRepository(session),
                    batch_id=args.batch_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
            _emit(
                {
                    "status": "OK",
                    "review_id": review.review_id,
                    "batch_id": review.batch_id,
                    "decision": review.decision.value,
                }
            )
            return 0 if review.decision.value == "APPROVED" else 1

        async with get_db_session() as session:
            stored = await VirtualOrderBatchRepository(session).get_batch(
                args.batch_id, now=now
            )
        if stored is None:
            raise ValueError("BATCH_NOT_FOUND")

        if args.status:
            outcome = evaluate_persisted_batch_readiness(stored)
            _emit(
                {
                    "status": "OK",
                    "batch_id": args.batch_id,
                    "source": stored.batch.source.value,
                    **summarize_batch_reviews(stored),
                    "submitted": False,
                    "oms_submit_attempted": False,
                }
            )
            return _EXIT[outcome]
        if args.replay_audit:
            _emit(
                {
                    "status": stored.replay_audit.status.value,
                    "batch_id": args.batch_id,
                    "audit_id": stored.replay_audit.audit_id,
                    "reason_codes": stored.replay_audit.reason_codes,
                    "impact_fingerprint": stored.replay_audit.impact_fingerprint,
                    "replay_fingerprint": stored.replay_audit.replay_fingerprint,
                }
            )
            return 0
        if args.export:
            content = (
                render_persisted_batch_markdown(stored)
                if args.format == "md"
                else json.dumps(export_persisted_batch_json(stored), ensure_ascii=False)
            )
            if args.output:
                Path(args.output).write_text(content + "\n", encoding="utf-8")
            else:
                print(content)
            return 0
    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _classify_error(exc)
    return 3


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
