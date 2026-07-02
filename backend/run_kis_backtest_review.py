"""P8I CLI for backtest / walk-forward evidence persistence, review, and export."""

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

from backend.backtest.models import BacktestResult, assert_backtest_safe
from backend.backtest.walkforward_models import (
    WalkForwardEvidence,
    assert_walkforward_safe,
)
from backend.backtest.persistence_export import (
    export_walkforward_review_json,
    render_walkforward_review_markdown,
    summarize_walkforward_evidence,
)
from backend.backtest.persistence_models import WalkForwardPersistenceStatus
from backend.backtest.persistence_repository import (
    BacktestResultRepository,
    WalkForwardRepository,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    WalkForwardPersistenceStatus.PROMOTION_CANDIDATE: 0,
    WalkForwardPersistenceStatus.NOT_READY: 2,
    WalkForwardPersistenceStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8I no-submit backtest / walk-forward persistence and review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("record_result", "record_walkforward", "status", "review", "export"):
        action.add_argument(f"--{name.replace('_', '-')}", dest=name, action="store_true")
    parser.add_argument("--walkforward-id")
    parser.add_argument("--result-json")
    parser.add_argument("--evidence-json")
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "secret", "token", "raw", "broker_order")):
        return 4
    if any(marker in message for marker in ("mismatch", "conflict")):
        return 1
    return 3


def _extract(document: Any, *keys: str) -> dict[str, Any]:
    if isinstance(document, dict):
        for key in keys:
            value = document.get(key)
            if isinstance(value, dict):
                return value
        if all(marker not in document for marker in ("summary",)):
            return document
    raise ValueError("P8I_EVIDENCE_REQUIRED")


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            if args.record_result:
                if not args.result_json:
                    raise ValueError("P8I_RESULT_JSON_REQUIRED")
                document = json.loads(Path(args.result_json).read_text(encoding="utf-8"))
                assert_backtest_safe(document)
                result = BacktestResult.model_validate(_extract(document, "backtest_result"))
                receipt = await BacktestResultRepository(session).record_result(result, now=now)
                await session.commit()
                _emit({**receipt.model_dump(mode="json"), "order_submission_allowed": False})
                return 0

            repository = WalkForwardRepository(session)
            if args.record_walkforward:
                if not args.evidence_json:
                    raise ValueError("P8I_EVIDENCE_JSON_REQUIRED")
                document = json.loads(Path(args.evidence_json).read_text(encoding="utf-8"))
                assert_walkforward_safe(document)
                evidence = WalkForwardEvidence.model_validate(
                    _extract(document, "walkforward_evidence")
                )
                receipt = await repository.record_evidence(evidence, now=now)
                await session.commit()
                stored = await repository.get_evidence(evidence.walkforward_id)
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "evidence_status": stored.evidence_status.value,
                        "analysis_only": True,
                        "order_submission_allowed": False,
                    }
                )
                return _EXIT[stored.evidence_status]

            if not args.walkforward_id:
                raise ValueError("P8I_WALKFORWARD_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P8I_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(
                    args.walkforward_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "review_id": event.review_id,
                        "decision": event.decision.value,
                        "walkforward_id": event.walkforward_id,
                        "order_submission_allowed": False,
                    }
                )
            stored = await repository.get_evidence(args.walkforward_id)
            if stored is None:
                raise ValueError("P8I_WALKFORWARD_NOT_FOUND")
            if args.export:
                content = (
                    render_walkforward_review_markdown(stored)
                    if args.format == "md"
                    else json.dumps(
                        export_walkforward_review_json(stored), ensure_ascii=False, indent=2
                    )
                )
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_walkforward_evidence(stored))
            return _EXIT[stored.evidence_status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
