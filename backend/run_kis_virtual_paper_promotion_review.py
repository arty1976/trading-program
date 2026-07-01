"""P7H CLI for paper-run review, promotion status, and safe export."""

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
from backend.portfolio.kis_virtual_paper_promotion_export import (
    export_paper_run_promotion_json,
    render_paper_run_promotion_markdown,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionStatus,
)
from backend.portfolio.kis_virtual_paper_promotion_repository import (
    VirtualPaperPromotionRepository,
)
from backend.portfolio.kis_virtual_paper_promotion_review import (
    submit_paper_run_review,
    summarize_paper_run_reviews,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    PaperRunPromotionStatus.READY: 0,
    PaperRunPromotionStatus.NOT_READY: 2,
    PaperRunPromotionStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7H no-submit paper-run review and promotion gate"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--status", action="store_true")
    action.add_argument("--review", action="store_true")
    action.add_argument("--promote", action="store_true")
    action.add_argument("--export", action="store_true")
    parser.add_argument("--paper-run-id", required=True)
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "forbidden", "secret")):
        return 4
    if any(marker in message for marker in ("mismatch", "conflict", "sealed")):
        return 1
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = VirtualPaperPromotionRepository(session)
            if args.review:
                if not args.decision:
                    raise ValueError("P7H_REVIEW_DECISION_REQUIRED")
                review = await submit_paper_run_review(
                    repository,
                    paper_run_id=args.paper_run_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                evidence = await repository.evaluate(args.paper_run_id, now=now)
                _emit(
                    {
                        "status": evidence.status.value,
                        "review_id": review.review_id,
                        "paper_run_id": review.paper_run_id,
                        "decision": review.decision.value,
                        "submitted": False,
                        "oms_submit_attempted": False,
                    }
                )
                return _EXIT[evidence.status]

            stored = await repository.get_promotion(args.paper_run_id)
            if stored is not None:
                evidence = stored.evidence
                reviews = stored.reviews
            else:
                evidence = await repository.evaluate(args.paper_run_id, now=now)
                reviews = await repository.list_reviews(args.paper_run_id)

            if args.promote:
                if evidence.status is PaperRunPromotionStatus.NOT_READY:
                    _emit(
                        {
                            "status": evidence.status.value,
                            "paper_run_id": evidence.paper_run_id,
                            "reason_codes": evidence.reason_codes,
                            "stored": False,
                            "submitted": False,
                            "oms_submit_attempted": False,
                        }
                    )
                    return 2
                receipt = await repository.record_promotion(evidence, now=now)
                await session.commit()
                _emit(
                    {
                        "status": receipt.status.value,
                        "promotion_id": receipt.promotion_id,
                        "paper_run_id": receipt.paper_run_id,
                        "stored": receipt.stored,
                        "idempotent": receipt.idempotent,
                        "submitted": False,
                        "oms_submit_attempted": False,
                    }
                )
                return _EXIT[receipt.status]

            if args.status:
                _emit(
                    {
                        "paper_run_id": evidence.paper_run_id,
                        "promotion_id": evidence.promotion_id,
                        **summarize_paper_run_reviews(evidence, reviews),
                        "persisted": stored is not None,
                        "reason_codes": evidence.reason_codes,
                        "submitted": False,
                        "order_endpoint_called": False,
                        "signing_endpoint_called": False,
                        "cash_order_endpoint_called": False,
                        "oms_submit_attempted": False,
                        "live_auto_enabled": False,
                        "kis_real_order_enabled": False,
                    }
                )
                return _EXIT[evidence.status]

            content = (
                render_paper_run_promotion_markdown(evidence, reviews)
                if args.format == "md"
                else json.dumps(
                    export_paper_run_promotion_json(evidence, reviews),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            if args.output:
                Path(args.output).write_text(content + "\n", encoding="utf-8")
            else:
                print(content)
            return _EXIT[evidence.status]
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
