"""P8S CLI for candidate canary execution persistence review (no submit)."""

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

from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
)
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateScoringCanaryExecutionEvidence,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_export import (
    export_stored_candidate_canary_execution_json,
    render_stored_candidate_canary_execution_markdown,
)
from backend.portfolio.factor_candidate_canary_execution_persistence_models import (
    CandidateCanaryExecutionPersistenceStatus,
)
from backend.portfolio.factor_candidate_canary_execution_repository import (
    CandidateCanaryExecutionRepository,
)
from backend.portfolio.factor_candidate_canary_execution_review import (
    submit_candidate_canary_execution_review,
    summarize_candidate_canary_execution,
)
from backend.portfolio.factor_candidate_canary_execution_review_rules import (
    CandidateCanaryExecutionReviewPolicy,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    CandidateCanaryExecutionPersistenceStatus.CANARY_REVIEW_CANDIDATE: 0,
    CandidateCanaryExecutionPersistenceStatus.REVIEW_ONLY: 0,
    CandidateCanaryExecutionPersistenceStatus.CANARY_BLOCKED: 1,
    CandidateCanaryExecutionPersistenceStatus.NOT_READY: 2,
    CandidateCanaryExecutionPersistenceStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8S candidate canary execution persistence review"
    )
    parser.add_argument("--record", help="Record execution evidence from JSON file")
    parser.add_argument("--review-json", help="Submit review from JSON file")
    parser.add_argument("--review-policy-json", help="Custom review policy JSON")
    parser.add_argument("--status", help="Query status by execution_id")
    parser.add_argument("--export", help="Export by execution_id")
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
        for marker in ("unsafe", "secret", "token", "raw", "broker_order")
    ):
        return 4
    return 3


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_candidate_scoring_canary_payload_safe(value)
    return value


def _load_policy(path: str | None) -> CandidateCanaryExecutionReviewPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return CandidateCanaryExecutionReviewPolicy.model_validate(document)


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.review_policy_json)

        if args.record:
            document = _load(args.record)
            evidence_payload = (
                document.get("candidate_scoring_canary_execution", document)
                if isinstance(document, dict)
                else document
            )
            evidence = CandidateScoringCanaryExecutionEvidence.model_validate(
                evidence_payload
            )
            async with get_db_session() as session:
                repository = CandidateCanaryExecutionRepository(session)
                receipt = await repository.record_evidence(evidence, now=now)
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "execution_id": receipt.execution_id,
                    "output_fingerprint": receipt.output_fingerprint,
                    "source_status": receipt.source_status,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                }
            )
            return 0

        if args.review_json:
            review_doc = _load(args.review_json)
            async with get_db_session() as session:
                review = await submit_candidate_canary_execution_review(
                    session,
                    review_doc["execution_id"],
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
                    "execution_id": review.execution_id,
                    "decision": review.decision.value,
                }
            )
            return 0

        if args.status:
            async with get_db_session() as session:
                repository = CandidateCanaryExecutionRepository(session)
                stored = await repository.get_execution(args.status, policy=policy)
            if stored is None:
                _emit({"status": "NOT_FOUND", "execution_id": args.status})
                return 2
            _emit(summarize_candidate_canary_execution(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        if args.export:
            async with get_db_session() as session:
                repository = CandidateCanaryExecutionRepository(session)
                stored = await repository.get_execution(args.export, policy=policy)
            if stored is None:
                _emit({"status": "NOT_FOUND", "execution_id": args.export})
                return 2
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_stored_candidate_canary_execution_json(stored),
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
                    render_stored_candidate_canary_execution_markdown(stored),
                    encoding="utf-8",
                )
            _emit(summarize_candidate_canary_execution(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P8S_NO_ACTION",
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
