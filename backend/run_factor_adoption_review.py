"""P8L CLI for factor comparison persistence, review, and adoption lifecycle."""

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

from backend.backtest.factor_adoption_export import (
    export_factor_adoption_json,
    render_factor_adoption_markdown,
    summarize_factor_comparison,
)
from backend.backtest.factor_adoption_models import FactorComparisonPersistenceStatus
from backend.backtest.factor_adoption_repository import FactorAdoptionRepository
from backend.backtest.factor_comparison_models import (
    FactorScoringComparisonEvidence,
    assert_factor_comparison_safe,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    FactorComparisonPersistenceStatus.ADOPTION_CANDIDATE: 0,
    FactorComparisonPersistenceStatus.NOT_READY: 2,
    FactorComparisonPersistenceStatus.FAIL: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8L no-submit factor scoring adoption review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    for name in (
        "record",
        "review",
        "adopt",
        "revoke_adoption",
        "active",
        "status",
        "export",
    ):
        action.add_argument(
            f"--{name.replace('_', '-')}", dest=name, action="store_true"
        )
    parser.add_argument("--comparison-id")
    parser.add_argument("--adoption-id")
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
    if any(
        marker in message
        for marker in (
            "unsafe",
            "forbidden",
            "secret",
            "token",
            "raw",
            "account",
            "hashkey",
            "tr_id",
            "broker_order_id",
        )
    ):
        return 4
    if any(
        marker in message
        for marker in (
            "mismatch",
            "conflict",
            "not_adoption_candidate",
            "source_not_approval_candidate",
            "active_adoption_exists",
            "multiple_active",
            "already_revoked",
        )
    ):
        return 1
    return 3


def _extract_evidence(document: Any) -> dict[str, Any]:
    assert_factor_comparison_safe(document)
    if isinstance(document, dict):
        payload = document.get("factor_comparison_evidence", document)
        if isinstance(payload, dict):
            return payload
    raise ValueError("P8L_COMPARISON_EVIDENCE_REQUIRED")


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = FactorAdoptionRepository(session)
            if args.record:
                if not args.evidence_json:
                    raise ValueError("P8L_EVIDENCE_JSON_REQUIRED")
                document = json.loads(
                    Path(args.evidence_json).read_text(encoding="utf-8")
                )
                evidence = FactorScoringComparisonEvidence.model_validate(
                    _extract_evidence(document)
                )
                receipt = await repository.record_comparison(evidence, now=now)
                await session.commit()
                stored = await repository.get_comparison(evidence.comparison_id)
                if stored is None:
                    raise ValueError("P8L_COMPARISON_NOT_FOUND_AFTER_RECORD")
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "comparison_status": stored.comparison_status.value,
                        "analysis_only": True,
                        "order_submission_allowed": False,
                    }
                )
                return _EXIT[stored.comparison_status]

            if args.active:
                resolution = await repository.resolve_active_adoption(now=now)
                _emit(resolution.model_dump(mode="json"))
                return 0 if resolution.resolved else 2

            if args.revoke_adoption:
                if not args.adoption_id:
                    raise ValueError("P8L_ADOPTION_ID_REQUIRED")
                event = await repository.record_revocation(
                    args.adoption_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "revocation_id": event.revocation_id,
                        "adoption_id": event.adoption_id,
                        "order_submission_allowed": False,
                    }
                )
                return 0

            if not args.comparison_id:
                raise ValueError("P8L_COMPARISON_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P8L_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(
                    args.comparison_id,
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
                        "comparison_id": event.comparison_id,
                        "order_submission_allowed": False,
                    }
                )
            elif args.adopt:
                event = await repository.record_adoption(
                    args.comparison_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "adoption_id": event.adoption_id,
                        "comparison_id": event.comparison_id,
                        "policy_version": event.policy_version,
                        "policy_fingerprint": event.policy_fingerprint,
                        "order_submission_allowed": False,
                    }
                )
                return 0

            stored = await repository.get_comparison(args.comparison_id)
            if stored is None:
                raise ValueError("P8L_COMPARISON_NOT_FOUND")
            if args.export:
                content = (
                    render_factor_adoption_markdown(stored)
                    if args.format == "md"
                    else json.dumps(
                        export_factor_adoption_json(stored),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_factor_comparison(stored))
            return _EXIT[stored.comparison_status]
    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
