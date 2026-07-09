"""P9H CLI for the RESET authorization gate (never applies the P8U transition)."""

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

from backend.portfolio.factor_candidate_confirm_transition_repository import (
    ConfirmTransitionRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_contracts import (
    CandidateResetAuthorizationContractError,
    reset_source_from_stored,
)
from backend.portfolio.factor_candidate_reset_authorization_export import (
    export_reset_authorization_json,
    render_reset_authorization_markdown,
)
from backend.portfolio.factor_candidate_reset_authorization_gate import (
    ResetAuthorizationPolicy,
    build_reset_authorization_action,
    evaluate_reset_authorization,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    append_reset_authorization_action,
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_models import (
    ResetAuthorizationAction,
    ResetAuthorizationStatus,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ResetAuthorizationStatus.RESET_AUTHORIZED: 0,
    ResetAuthorizationStatus.AUTHORIZATION_PENDING: 2,
    ResetAuthorizationStatus.AUTHORIZATION_PARTIALLY_APPROVED: 2,
    ResetAuthorizationStatus.AUTHORIZATION_REJECTED: 1,
    ResetAuthorizationStatus.AUTHORIZATION_WITHDRAWN: 1,
    ResetAuthorizationStatus.AUTHORIZATION_EXPIRED: 1,
    ResetAuthorizationStatus.AUTHORIZATION_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9H RESET authorization gate (never applies the P8U transition)"
    )
    parser.add_argument("--close-apply-id", required=True, help="P9E CTAE close id")
    parser.add_argument("--journal-path", required=True, help="P9H authorization journal")
    parser.add_argument("--activation-journal-path", help="P8U activation journal")
    parser.add_argument("--action", choices=[i.value for i in ResetAuthorizationAction])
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
            "not_closed",
        )
    ):
        return 4
    return 3


def _load_policy(path: str | None) -> ResetAuthorizationPolicy | None:
    if path is None:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    return ResetAuthorizationPolicy.model_validate(document)


async def _load_close_evidence(close_apply_id: str, policy=None):
    """Return (close_evidence, chain_close_verified). Evidence may be unclosed."""
    async with get_db_session() as session:
        stored = await ConfirmTransitionRepository(session).get_apply(close_apply_id)
    if stored is None:
        return None, False
    try:
        return reset_source_from_stored(stored, policy=policy), True
    except CandidateResetAuthorizationContractError:
        return stored.evidence, False


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        policy = _load_policy(args.policy_json)
        close_evidence, chain_close_verified = await _load_close_evidence(
            args.close_apply_id
        )
        if close_evidence is None:
            _emit({"status": "NOT_FOUND", "close_apply_id": args.close_apply_id})
            return 2
        journal_state = replay_reset_authorization_journal(args.journal_path)

        if args.action:
            if not args.operator or not args.reason:
                _emit({"error": "P9H_OPERATOR_AND_REASON_REQUIRED"})
                return 3
            if not chain_close_verified:
                _emit(
                    {
                        "error": "P9H_ROLLBACK_CHAIN_NOT_CLOSED",
                        "reason": "the source rollback chain is not cleanly closed",
                    }
                )
                return 4
            action = ResetAuthorizationAction(args.action)
            evidence = build_reset_authorization_action(
                close_evidence,
                action,
                now=now,
                operator_name=args.operator,
                reason=args.reason,
                journal_state=journal_state,
                policy=policy,
            )
            append_reset_authorization_action(args.journal_path, evidence)
            _emit(
                {
                    "action": action.value,
                    "action_id": evidence.action_id,
                    "close_apply_id": evidence.close_apply_id,
                    "operator_name": evidence.operator_action.operator_name,
                    "reset_applied": False,
                    "transition_applied": False,
                }
            )
            return 0

        if args.status or args.export:
            if not args.activation_journal_path:
                _emit({"error": "P9H_ACTIVATION_JOURNAL_REQUIRED"})
                return 3
            activation_state = replay_ranking_activation_journal(
                args.activation_journal_path
            )
            evidence = evaluate_reset_authorization(
                close_evidence,
                chain_close_verified=chain_close_verified,
                journal_state=journal_state,
                activation_state=activation_state,
                now=now,
                policy=policy,
            )
            if args.export:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_reset_authorization_json(evidence),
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
                        render_reset_authorization_markdown(evidence), encoding="utf-8"
                    )
            _emit(
                {
                    "authorization_id": evidence.authorization_id,
                    "status": evidence.status.value,
                    "lifecycle": evidence.lifecycle.value,
                    "close_apply_id": evidence.close_apply_id,
                    "summary_id": evidence.summary_id,
                    "approval_count": evidence.approval_count,
                    "required_approvals": evidence.required_approvals,
                    "activation_binding_verified": evidence.activation_binding_verified,
                    "chain_close_verified": evidence.chain_close_verified,
                    "observed_activation_state": evidence.observed_activation_state.value,
                    "expires_at": (
                        evidence.expires_at.isoformat() if evidence.expires_at else None
                    ),
                    "reset_authorized": evidence.reset_authorized,
                    "reset_applied": False,
                    "transition_applied": False,
                    "ranking_replacement_blocked": True,
                }
            )
            return _EXIT[evidence.status]

        _emit({"error": "P9H_NO_ACTION", "reason": "specify --action or --status"})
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
