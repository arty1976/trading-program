"""P8Y CLI for candidate daily monitoring persistence review (no submit)."""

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

from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_payload_safe,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringSummary,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_export import (
    export_stored_daily_monitoring_json,
    render_stored_daily_monitoring_markdown,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    DailyMonitoringPersistenceStatus,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_daily_monitoring_review import (
    submit_daily_monitoring_review,
    summarize_daily_monitoring,
)
from backend.portfolio.factor_candidate_daily_monitoring_review_rules import (
    DailyMonitoringReviewPolicy,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    DailyMonitoringPersistenceStatus.MONITORING_PLANNED: 0,
    DailyMonitoringPersistenceStatus.MONITORING_CLEAR: 0,
    DailyMonitoringPersistenceStatus.ACKNOWLEDGED: 0,
    DailyMonitoringPersistenceStatus.DISMISSED: 0,
    DailyMonitoringPersistenceStatus.MONITORING_ATTENTION: 1,
    DailyMonitoringPersistenceStatus.MONITORING_BREACH: 1,
    DailyMonitoringPersistenceStatus.ROLLBACK_REVIEW_CANDIDATE: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8Y candidate daily monitoring persistence review"
    )
    parser.add_argument("--record", help="Record monitoring summary from JSON file")
    parser.add_argument("--review-json", help="Submit review from JSON file")
    parser.add_argument("--review-policy-json", help="Custom review policy JSON")
    parser.add_argument("--status", help="Query status by summary_id")
    parser.add_argument("--export", help="Export by summary_id")
    parser.add_argument("--output-json", help="Write JSON export to file")
    parser.add_argument("--output-md", help="Write Markdown export to file")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in ("unsafe", "secret", "token", "raw", "broker_order", "forbidden")
    ):
        return 4
    return 3


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_daily_capture_payload_safe(value)
    return value


def _load_policy(path: str | None) -> DailyMonitoringReviewPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return DailyMonitoringReviewPolicy.model_validate(document)


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.review_policy_json)

        if args.record:
            document = _load(args.record)
            summary_payload = (
                document.get("candidate_daily_capture_monitoring", document)
                if isinstance(document, dict)
                else document
            )
            summary = DailyCaptureMonitoringSummary.model_validate(summary_payload)
            async with get_db_session() as session:
                repository = CandidateDailyMonitoringRepository(session)
                receipt = await repository.record_summary(summary, now=now)
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "summary_id": receipt.summary_id,
                    "output_fingerprint": receipt.output_fingerprint,
                    "monitoring_status": receipt.monitoring_status,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                }
            )
            return 0

        if args.review_json:
            review_doc = _load(args.review_json)
            async with get_db_session() as session:
                review = await submit_daily_monitoring_review(
                    session,
                    review_doc["summary_id"],
                    operator_name=review_doc["operator_name"],
                    decision=review_doc["decision"],
                    reason=review_doc["reason"],
                    now=now,
                    policy=policy,
                )
                await session.commit()
            _emit(
                {
                    "action": "review",
                    "review_id": review.review_id,
                    "summary_id": review.summary_id,
                    "decision": review.decision.value,
                }
            )
            return 0

        if args.status:
            async with get_db_session() as session:
                repository = CandidateDailyMonitoringRepository(session)
                stored = await repository.get_summary(args.status, policy=policy)
            if stored is None:
                _emit({"status": "NOT_FOUND", "summary_id": args.status})
                return 2
            _emit(summarize_daily_monitoring(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        if args.export:
            async with get_db_session() as session:
                repository = CandidateDailyMonitoringRepository(session)
                stored = await repository.get_summary(args.export, policy=policy)
            if stored is None:
                _emit({"status": "NOT_FOUND", "summary_id": args.export})
                return 2
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_stored_daily_monitoring_json(stored),
                        ensure_ascii=False,
                        indent=2,
                    )
                    + "\n",
                    encoding="utf-8",
                )
            if args.output_md:
                target = Path(args.output_md)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    render_stored_daily_monitoring_markdown(stored),
                    encoding="utf-8",
                )
            _emit(summarize_daily_monitoring(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P8Y_NO_ACTION",
                "reason": "specify --record, --review-json, --status, or --export",
            }
        )
        return 3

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
