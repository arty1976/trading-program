"""P8Z CLI for the REQUEST_ROLLBACK authorization gate (no transition applied)."""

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

from backend.portfolio.factor_candidate_daily_monitoring_persistence_contracts import (
    assert_daily_monitoring_rollback_candidate,
)
from backend.portfolio.factor_candidate_daily_monitoring_persistence_models import (
    RankingRollbackReviewCandidate,
)
from backend.portfolio.factor_candidate_daily_monitoring_repository import (
    CandidateDailyMonitoringRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_export import (
    export_request_rollback_authorization_json,
    render_request_rollback_authorization_markdown,
)
from backend.portfolio.factor_candidate_rollback_authorization_gate import (
    RollbackAuthorizationPolicy,
    build_rollback_authorization_action,
    evaluate_request_rollback_authorization,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    append_rollback_authorization_action,
    replay_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RollbackAuthorizationAction,
    RollbackAuthorizationStatus,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    RollbackAuthorizationStatus.REQUEST_ROLLBACK_AUTHORIZED: 0,
    RollbackAuthorizationStatus.AUTHORIZATION_PENDING: 2,
    RollbackAuthorizationStatus.AUTHORIZATION_REJECTED: 1,
    RollbackAuthorizationStatus.AUTHORIZATION_WITHDRAWN: 1,
    RollbackAuthorizationStatus.AUTHORIZATION_EXPIRED: 1,
    RollbackAuthorizationStatus.AUTHORIZATION_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8Z REQUEST_ROLLBACK authorization gate (never applies P8U)"
    )
    parser.add_argument("--summary-id", required=True, help="P8Y CDMS summary id")
    parser.add_argument("--candidate-id", help="P8Y DMRC candidate id (disambiguation)")
    parser.add_argument("--journal-path", required=True, help="P8Z authorization journal")
    parser.add_argument("--activation-journal-path", help="P8U activation journal")
    parser.add_argument("--action", choices=[item.value for item in RollbackAuthorizationAction])
    parser.add_argument("--operator", help="Operator name for --action")
    parser.add_argument("--reason", help="Operator reason for --action")
    parser.add_argument("--policy-json", help="Custom authorization policy JSON")
    parser.add_argument("--status", action="store_true", help="Evaluate authorization")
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


def _load_policy(path: str | None) -> RollbackAuthorizationPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return RollbackAuthorizationPolicy.model_validate(document)


async def _load_candidate(
    summary_id: str, candidate_id: str | None
) -> RankingRollbackReviewCandidate:
    async with get_db_session() as session:
        stored = await CandidateDailyMonitoringRepository(session).get_summary(summary_id)
    if stored is None:
        raise RuntimeError("P8Z_SUMMARY_NOT_FOUND")
    # Only a P8Y ROLLBACK_REVIEW_CANDIDATE summary may enter the P8Z gate.
    assert_daily_monitoring_rollback_candidate(stored)
    candidates = stored.rollback_candidates
    if candidate_id is not None:
        candidates = [c for c in candidates if c.candidate_id == candidate_id]
    if len(candidates) != 1:
        raise RuntimeError("P8Z_CANDIDATE_NOT_RESOLVED")
    return candidates[0]


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.policy_json)
        candidate = await _load_candidate(args.summary_id, args.candidate_id)
        journal_state = replay_rollback_authorization_journal(args.journal_path)

        if args.action:
            if not args.operator or not args.reason:
                _emit({"error": "P8Z_OPERATOR_AND_REASON_REQUIRED"})
                return 3
            action = RollbackAuthorizationAction(args.action)
            evidence = build_rollback_authorization_action(
                candidate,
                action,
                now=now,
                operator_name=args.operator,
                reason=args.reason,
                journal_state=journal_state,
                policy=policy,
            )
            append_rollback_authorization_action(args.journal_path, evidence)
            _emit(
                {
                    "action": action.value,
                    "action_id": evidence.action_id,
                    "candidate_id": evidence.candidate_id,
                    "operator_name": evidence.operator_action.operator_name,
                    "transition_applied": False,
                }
            )
            return 0

        if args.status or args.output_json or args.output_md:
            if not args.activation_journal_path:
                _emit({"error": "P8Z_ACTIVATION_JOURNAL_REQUIRED"})
                return 3
            activation_state = replay_ranking_activation_journal(
                args.activation_journal_path
            )
            evidence = evaluate_request_rollback_authorization(
                candidate,
                journal_state,
                activation_state,
                now=now,
                policy=policy,
            )
            if args.output_json:
                target = Path(args.output_json)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    json.dumps(
                        export_request_rollback_authorization_json(evidence),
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
                    render_request_rollback_authorization_markdown(evidence),
                    encoding="utf-8",
                )
            _emit(
                {
                    "authorization_id": evidence.authorization_id,
                    "status": evidence.status.value,
                    "lifecycle": evidence.lifecycle.value,
                    "candidate_id": evidence.candidate_id,
                    "approval_count": evidence.approval_count,
                    "required_approval_count": evidence.required_approval_count,
                    "activation_binding_verified": evidence.activation_binding_verified,
                    "expires_at": (
                        evidence.expires_at.isoformat() if evidence.expires_at else None
                    ),
                    "transition_applied": False,
                    "rollback_executed": False,
                    "ranking_replacement_blocked": True,
                }
            )
            return _EXIT[evidence.status]

        _emit(
            {
                "error": "P8Z_NO_ACTION",
                "reason": "specify --action or --status",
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
