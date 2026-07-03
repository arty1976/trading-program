"""P8O CLI for candidate shadow rollout review (no submit)."""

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

from backend.portfolio.factor_candidate_shadow_contracts import (
    assert_candidate_shadow_safe,
)
from backend.portfolio.factor_candidate_shadow_export import (
    export_stored_candidate_shadow_json,
    render_stored_candidate_shadow_markdown,
)
from backend.portfolio.factor_candidate_shadow_models import (
    FactorCandidateShadowEvidence,
)
from backend.portfolio.factor_candidate_shadow_persistence_models import (
    CandidateShadowPersistenceStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import (
    CandidateShadowRepository,
)
from backend.portfolio.factor_candidate_shadow_review import (
    submit_candidate_shadow_review,
    summarize_candidate_shadow,
)
from backend.portfolio.factor_candidate_shadow_rollout_rules import (
    CandidateShadowRolloutPolicy,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    CandidateShadowPersistenceStatus.ROLLOUT_REVIEW_CANDIDATE: 0,
    CandidateShadowPersistenceStatus.REVIEW_ONLY: 0,
    CandidateShadowPersistenceStatus.ROLLOUT_BLOCKED: 1,
    CandidateShadowPersistenceStatus.NOT_READY: 2,
    CandidateShadowPersistenceStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8O candidate shadow rollout review"
    )
    parser.add_argument("--record", help="Record evidence from JSON file")
    parser.add_argument("--review-json", help="Submit review from JSON file")
    parser.add_argument("--rollout-policy-json", help="Custom rollout policy JSON")
    parser.add_argument("--status", help="Query status by shadow_validation_id")
    parser.add_argument("--export", help="Export by shadow_validation_id")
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
    assert_candidate_shadow_safe(value)
    return value


def _load_policy(path: str | None) -> CandidateShadowRolloutPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return CandidateShadowRolloutPolicy.model_validate(document)


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.rollout_policy_json)

        if args.record:
            document = _load(args.record)
            evidence_payload = (
                document.get("factor_candidate_shadow_validation", document)
                if isinstance(document, dict)
                else document
            )
            evidence = FactorCandidateShadowEvidence.model_validate(
                evidence_payload
            )
            async with get_db_session() as session:
                repository = CandidateShadowRepository(session)
                receipt = await repository.record_evidence(evidence, now=now)
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "shadow_validation_id": receipt.shadow_validation_id,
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
                review = await submit_candidate_shadow_review(
                    session,
                    review_doc["shadow_validation_id"],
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
                    "shadow_validation_id": review.shadow_validation_id,
                    "decision": review.decision.value,
                }
            )
            return 0

        if args.status:
            async with get_db_session() as session:
                repository = CandidateShadowRepository(session)
                stored = await repository.get_evidence(
                    args.status, policy=policy
                )
            if stored is None:
                _emit({"status": "NOT_FOUND", "shadow_validation_id": args.status})
                return 2
            _emit(summarize_candidate_shadow(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        if args.export:
            async with get_db_session() as session:
                repository = CandidateShadowRepository(session)
                stored = await repository.get_evidence(
                    args.export, policy=policy
                )
            if stored is None:
                _emit({"status": "NOT_FOUND", "shadow_validation_id": args.export})
                return 2
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_stored_candidate_shadow_json(stored),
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
                    render_stored_candidate_shadow_markdown(stored),
                    encoding="utf-8",
                )
            _emit(summarize_candidate_shadow(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        _emit({"error": "P8O_NO_ACTION", "reason": "specify --record, --review-json, --status, or --export"})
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
