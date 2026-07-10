"""P9L CLI for new-rollout-cycle readiness (no rollout start, no apply, no submit)."""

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
from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_contracts import (
    build_new_rollout_readiness_evidence,
    build_new_rollout_readiness_lineage,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_export import (
    export_stored_new_rollout_readiness_json,
    render_stored_new_rollout_readiness_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_models import (
    NewRolloutReadinessStatus,
)
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_repository import (
    ResetAuthorizationRepository,
)
from backend.portfolio.factor_candidate_reset_transition_repository import (
    ResetTransitionRepository,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    NewRolloutReadinessStatus.NEW_ROLLOUT_READY_CANDIDATE: 0,
    NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_BLOCKED: 1,
    NewRolloutReadinessStatus.NEW_ROLLOUT_READINESS_DISPUTED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9L new rollout cycle readiness gate"
    )
    parser.add_argument("--record", help="Record readiness for a P9J RESET apply id (RSTE)")
    parser.add_argument("--activation-journal-path", help="Live P8U journal (CRAT lineage)")
    parser.add_argument("--status", help="Query readiness by readiness_id")
    parser.add_argument("--export", help="Export readiness by readiness_id")
    parser.add_argument("--review", help="Record ACK/DISPUTE for a readiness_id")
    parser.add_argument("--decision", choices=["ACK", "DISPUTE"])
    parser.add_argument("--operator")
    parser.add_argument("--reason")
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
        for marker in (
            "unsafe",
            "forbidden",
            "no_execution",
            "network",
            "mismatch",
            "conflict",
            "not_aware",
        )
    ):
        return 4
    return 3


def _summarize(stored) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "readiness_id": evidence.readiness_id,
        "recorded_status": evidence.readiness_status.value,
        "derived_status": stored.evidence_status.value,
        "new_rollout_ready_candidate": evidence.new_rollout_ready_candidate,
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "reset_cycle_status": evidence.reset_cycle_status.value,
        "rollback_chain_close_status": evidence.rollback_chain_close_status.value,
        "authorization_currently_expired": evidence.authorization_currently_expired,
        "authorization_revoked_after_evidence": (
            evidence.authorization_revoked_after_evidence
        ),
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "readiness_reason_codes": list(evidence.readiness_reason_codes),
        "new_rollout_started": False,
        "transition_applied": False,
        "reset_applied": False,
        "order_oms_kis_network_calls": 0,
    }


async def _load_sources(session, reset_apply_id: str, *, now: datetime):
    stored_reset = await ResetTransitionRepository(session).get_apply(reset_apply_id)
    if stored_reset is None:
        return None, None, None, "P9J_RESET_APPLY"
    close_id = stored_reset.evidence.close_apply_id
    stored_close = await ConfirmTransitionRepository(session).get_apply(close_id)
    if stored_close is None:
        return stored_reset, None, None, "P9E_ROLLBACK_CLOSE"
    authorization_id = stored_reset.evidence.authorization_id
    stored_authorization = await ResetAuthorizationRepository(session).get_authorization(
        authorization_id, now=now
    )
    if stored_authorization is None:
        return stored_reset, stored_close, None, "P9K_RESET_AUTHORIZATION"
    return stored_reset, stored_close, stored_authorization, None


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        if args.record:
            if not args.activation_journal_path:
                _emit({"error": "P9L_ACTIVATION_JOURNAL_REQUIRED"})
                return 3
            activation_lineage = read_ranking_activation_journal(
                args.activation_journal_path
            )
            async with get_db_session() as session:
                reset, close, authorization, missing = await _load_sources(
                    session, args.record, now=now
                )
                if missing is not None:
                    _emit({"status": "NOT_FOUND", "missing_source": missing})
                    return 2
                evidence, confirm_txn, reset_txn = build_new_rollout_readiness_evidence(
                    reset,
                    authorization,
                    close,
                    activation_lineage,
                    evaluated_at=now,
                    generated_at=now,
                )
                lineage = build_new_rollout_readiness_lineage(
                    evidence, confirm_txn, reset_txn
                )
                receipt = await NewRolloutReadinessRepository(session).record_readiness(
                    evidence, lineage=lineage, now=now
                )
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "readiness_id": receipt.readiness_id,
                    "source_status": receipt.source_status,
                    "lineage_row_count": receipt.lineage_row_count,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "new_rollout_started": False,
                    "transition_applied": False,
                    "reset_applied": False,
                }
            )
            return 0

        if args.review:
            if not args.decision or not args.operator or not args.reason:
                _emit({"error": "P9L_REVIEW_ARGS_REQUIRED"})
                return 3
            async with get_db_session() as session:
                review = await NewRolloutReadinessRepository(session).record_review(
                    args.review,
                    operator_name=args.operator,
                    decision=args.decision,
                    reason=args.reason,
                    now=now,
                )
                await session.commit()
            _emit(
                {
                    "action": "review",
                    "review_id": review.review_id,
                    "decision": review.decision.value,
                    "readiness_id": review.readiness_id,
                }
            )
            return 0 if args.decision == "ACK" else 1

        if args.status or args.export:
            readiness_id = args.status or args.export
            live_lineage = (
                read_ranking_activation_journal(args.activation_journal_path)
                if args.activation_journal_path
                else None
            )
            async with get_db_session() as session:
                stored = await NewRolloutReadinessRepository(session).get_readiness(
                    readiness_id, now=now, live_activation_lineage=live_lineage
                )
            if stored is None:
                _emit({"status": "NOT_FOUND", "readiness_id": readiness_id})
                return 2
            if args.export:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_new_rollout_readiness_json(stored),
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
                        render_stored_new_rollout_readiness_markdown(stored),
                        encoding="utf-8",
                    )
            _emit(_summarize(stored))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P9L_NO_ACTION",
                "reason": "specify --record, --status, --export, or --review",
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
