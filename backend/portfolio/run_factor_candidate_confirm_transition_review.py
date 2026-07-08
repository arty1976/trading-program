"""P9E CLI for confirm transition persistence review (no submit, no rollback)."""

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

from backend.portfolio.factor_candidate_confirm_authorization_manifest import (
    read_confirm_authorization_journal,
)
from backend.portfolio.factor_candidate_confirm_transition_contracts import (
    assert_confirm_transition_payload_safe,
)
from backend.portfolio.factor_candidate_confirm_transition_models import (
    ConfirmTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_export import (
    export_stored_confirm_transition_json,
    render_stored_confirm_transition_markdown,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_models import (
    ConfirmTransitionPersistenceStatus,
)
from backend.portfolio.factor_candidate_confirm_transition_persistence_review import (
    submit_confirm_transition_review,
    summarize_confirm_transition_apply,
)
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_confirm_transition_review_rules import (
    ConfirmTransitionReviewPolicy,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ConfirmTransitionPersistenceStatus.ROLLBACK_CHAIN_CLOSED: 0,
    ConfirmTransitionPersistenceStatus.CLOSE_DISPUTED: 1,
    ConfirmTransitionPersistenceStatus.CLOSE_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9E confirm transition persistence review"
    )
    parser.add_argument("--record", help="Record P9D apply evidence from JSON file")
    parser.add_argument(
        "--activation-journal-path", help="P8U journal supplying the CRAT lineage"
    )
    parser.add_argument(
        "--authorization-journal-path", help="P9C journal supplying the CFAA lineage"
    )
    parser.add_argument("--review-json", help="Submit review from JSON file")
    parser.add_argument("--review-policy-json", help="Custom review policy JSON")
    parser.add_argument("--status", help="Query status by apply_id")
    parser.add_argument("--export", help="Export by apply_id")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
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
    assert_confirm_transition_payload_safe(value)
    return value


def _load_policy(path: str | None) -> ConfirmTransitionReviewPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return ConfirmTransitionReviewPolicy.model_validate(document)


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.review_policy_json)

        if args.record:
            if not args.activation_journal_path or not args.authorization_journal_path:
                _emit({"error": "P9E_BOTH_JOURNALS_REQUIRED"})
                return 3
            document = _load(args.record)
            evidence_payload = (
                document.get("confirm_transition_apply", document)
                if isinstance(document, dict)
                else document
            )
            evidence = ConfirmTransitionApplyEvidence.model_validate(evidence_payload)

            transition_lineage = read_ranking_activation_journal(
                args.activation_journal_path
            )
            if evidence.transition_applied:
                # Only the chain up to and including the applied transition belongs
                # to this apply; anything appended later is a different decision.
                index = next(
                    (
                        i
                        for i, t in enumerate(transition_lineage)
                        if t.transition_id == evidence.applied_transition_id
                    ),
                    None,
                )
                if index is None:
                    _emit({"error": "P9E_APPLIED_TRANSITION_NOT_IN_JOURNAL"})
                    return 3
                transition_lineage = transition_lineage[: index + 1]
            authorization_lineage = read_confirm_authorization_journal(
                args.authorization_journal_path
            )

            async with get_db_session() as session:
                repository = ConfirmTransitionRepository(session)
                receipt = await repository.record_apply(
                    evidence,
                    transition_lineage=transition_lineage,
                    authorization_lineage=authorization_lineage,
                    now=now,
                )
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "apply_id": receipt.apply_id,
                    "source_status": receipt.source_status,
                    "transition_lineage_row_count": receipt.transition_lineage_row_count,
                    "authorization_lineage_row_count": receipt.authorization_lineage_row_count,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "rollback_executed": False,
                }
            )
            return 0

        if args.review_json:
            review_doc = _load(args.review_json)
            async with get_db_session() as session:
                review = await submit_confirm_transition_review(
                    session,
                    review_doc["apply_id"],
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
                    "apply_id": review.apply_id,
                    "decision": review.decision.value,
                }
            )
            return 0

        if args.status or args.export:
            apply_id = args.status or args.export
            async with get_db_session() as session:
                repository = ConfirmTransitionRepository(session)
                stored = await repository.get_apply(apply_id, policy=policy)
            if stored is None:
                _emit({"status": "NOT_FOUND", "apply_id": apply_id})
                return 2
            if args.export:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_confirm_transition_json(stored),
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
                        render_stored_confirm_transition_markdown(stored),
                        encoding="utf-8",
                    )
            _emit(summarize_confirm_transition_apply(stored, policy=policy))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P9E_NO_ACTION",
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
