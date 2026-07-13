"""P9M CLI for new-rollout start authorization (never applies ARM_DRY_RUN)."""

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
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_export import (
    export_new_rollout_start_authorization_json,
    render_new_rollout_start_authorization_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_gate import (
    NewRolloutStartAuthorizationPolicy,
    build_new_rollout_start_authorization_action,
    evaluate_new_rollout_start_authorization,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    append_new_rollout_start_authorization_action,
    replay_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationAction,
    NewRolloutStartAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    NewRolloutStartAuthorizationStatus.NEW_ROLLOUT_START_AUTHORIZED: 0,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_PENDING: 2,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_PARTIALLY_APPROVED: 2,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_REJECTED: 1,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_WITHDRAWN: 1,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_EXPIRED: 1,
    NewRolloutStartAuthorizationStatus.AUTHORIZATION_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9M new rollout start authorization gate"
    )
    parser.add_argument("--readiness-id", required=True, help="P9L NRRE readiness id")
    parser.add_argument("--journal-path", required=True, help="P9M authorization journal")
    parser.add_argument("--activation-journal-path", help="Live P8U journal")
    parser.add_argument(
        "--action", choices=[item.value for item in NewRolloutStartAuthorizationAction]
    )
    parser.add_argument("--operator", help="Operator name for --action")
    parser.add_argument("--reason", help="Operator reason for --action")
    parser.add_argument("--policy-json", help="Custom authorization policy JSON")
    parser.add_argument("--status", action="store_true", help="Evaluate authorization")
    parser.add_argument("--export", action="store_true", help="Export evaluated evidence")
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
            "secret",
            "token",
            "raw",
            "broker_order",
            "forbidden",
            "mismatch",
            "not_ready",
            "drift",
            "not_aware",
        )
    ):
        return 4
    return 3


def _load_policy(path: str | None) -> NewRolloutStartAuthorizationPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return NewRolloutStartAuthorizationPolicy.model_validate(document)


async def _load_readiness(readiness_id: str, *, now: datetime, live_lineage):
    async with get_db_session() as session:
        return await NewRolloutReadinessRepository(session).get_readiness(
            readiness_id,
            now=now,
            live_activation_lineage=live_lineage,
        )


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        if not getattr(args, "readiness_id", None):
            _emit({"error": "P9M_READINESS_ID_REQUIRED"})
            return 3
        if not getattr(args, "journal_path", None):
            _emit({"error": "P9M_JOURNAL_PATH_REQUIRED"})
            return 3
        if args.action or args.status or args.export:
            if not args.activation_journal_path:
                _emit({"error": "P9M_ACTIVATION_JOURNAL_REQUIRED"})
                return 3
            live_lineage = read_ranking_activation_journal(args.activation_journal_path)
        else:
            live_lineage = None

        policy = _load_policy(args.policy_json)
        stored = await _load_readiness(
            args.readiness_id,
            now=now,
            live_lineage=live_lineage,
        )
        if stored is None:
            _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
            return 2

        journal_state = replay_new_rollout_start_authorization_journal(
            args.journal_path
        )

        if args.action:
            if not args.operator or not args.reason:
                _emit({"error": "P9M_OPERATOR_AND_REASON_REQUIRED"})
                return 3
            action = NewRolloutStartAuthorizationAction(args.action)
            evidence = build_new_rollout_start_authorization_action(
                stored,
                action,
                now=now,
                operator_name=args.operator,
                reason=args.reason,
                journal_state=journal_state,
                policy=policy,
                live_activation_lineage=live_lineage,
            )
            append_new_rollout_start_authorization_action(args.journal_path, evidence)
            _emit(
                {
                    "action": action.value,
                    "action_id": evidence.action_id,
                    "readiness_id": evidence.readiness_id,
                    "operator_name": evidence.operator_action.operator_name,
                    "rollout_started": False,
                    "transition_applied": False,
                    "arm_dry_run_applied": False,
                }
            )
            return 0

        if args.status or args.export:
            evidence = evaluate_new_rollout_start_authorization(
                stored,
                journal_state=journal_state,
                activation_lineage=live_lineage,
                now=now,
                policy=policy,
            )
            if args.export:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_new_rollout_start_authorization_json(evidence),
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
                        render_new_rollout_start_authorization_markdown(evidence),
                        encoding="utf-8",
                    )
            _emit(
                {
                    "authorization_id": evidence.authorization_id,
                    "status": evidence.status.value,
                    "lifecycle": evidence.lifecycle.value,
                    "readiness_id": evidence.readiness_id,
                    "approval_count": evidence.approval_count,
                    "required_approvals": evidence.required_approvals,
                    "readiness_verified": evidence.readiness_verified,
                    "activation_binding_verified": (
                        evidence.activation_binding_verified
                    ),
                    "lineage_verified": evidence.lineage_verified,
                    "observed_activation_state": (
                        evidence.observed_activation_state.value
                    ),
                    "observed_output_mode": evidence.observed_output_mode.value,
                    "expires_at": (
                        evidence.expires_at.isoformat()
                        if evidence.expires_at
                        else None
                    ),
                    "start_authorized": evidence.start_authorized,
                    "rollout_started": False,
                    "transition_applied": False,
                    "arm_dry_run_applied": False,
                    "ranking_replacement_blocked": True,
                    "order_oms_kis_network_calls": 0,
                }
            )
            return _EXIT[evidence.status]

        _emit(
            {
                "error": "P9M_NO_ACTION",
                "reason": "specify --action, --status, or --export",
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
