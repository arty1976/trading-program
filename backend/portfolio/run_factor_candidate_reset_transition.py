"""P9I CLI: apply the P8U RESET transition (journal only, no rollback)."""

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
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_reset_authorization_manifest import (
    replay_reset_authorization_journal,
)
from backend.portfolio.factor_candidate_reset_transition_applier import (
    apply_reset_transition,
    load_stored_close,
    preflight_reset_transition_apply,
)
from backend.portfolio.factor_candidate_reset_transition_contracts import (
    reset_transition_authorization_from_document,
)
from backend.portfolio.factor_candidate_reset_transition_export import (
    export_reset_transition_apply_json,
    render_reset_transition_apply_markdown,
)
from backend.portfolio.factor_candidate_reset_transition_models import (
    ResetTransitionApplyStatus,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ResetTransitionApplyStatus.RESET_APPLIED: 0,
    ResetTransitionApplyStatus.RESET_APPLY_BLOCKED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9I apply the P8U RESET transition (no system rollback)"
    )
    parser.add_argument("--authorization-json", required=True, help="P9H export JSON")
    parser.add_argument("--activation-journal-path", required=True, help="P8U journal")
    parser.add_argument(
        "--authorization-journal-path", required=True, help="P9H authorization journal"
    )
    parser.add_argument("--operator", required=True, help="Applier (must be an approver)")
    parser.add_argument("--reason", help="Operator reason recorded on the transition")
    parser.add_argument("--apply-manifest-path", help="P9I apply evidence manifest")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually append the P8U RESET transition (default is preflight only)",
    )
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


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        document = json.loads(Path(args.authorization_json).read_text(encoding="utf-8"))
        authorization = reset_transition_authorization_from_document(document)

        if not args.apply:
            async with get_db_session() as session:
                stored_close = await load_stored_close(session, authorization)
            preflight = preflight_reset_transition_apply(
                authorization,
                activation_transitions=read_ranking_activation_journal(
                    args.activation_journal_path
                ),
                authorization_state=replay_reset_authorization_journal(
                    args.authorization_journal_path
                ),
                stored_close=stored_close,
                applier_operator_name=args.operator,
                now=now,
            )
            _emit(
                {
                    "mode": "preflight",
                    "authorization_id": authorization.authorization_id,
                    "blocked": preflight.blocked,
                    "activation_binding_verified": preflight.binding_verified,
                    "authorization_still_authorized": preflight.still_authorized,
                    "authorization_within_ttl": preflight.within_ttl,
                    "close_still_closed": preflight.close_still_closed,
                    "source_state_ok": preflight.source_state_ok,
                    "head_is_confirm_rollback": preflight.head_is_confirm_rollback,
                    "applier_is_approver": preflight.applier_is_approver,
                    "observed_activation_state": preflight.observed_state.value,
                    "observed_output_mode": preflight.observed_output_mode.value,
                    "reason_codes": sorted(preflight.reason_codes),
                    "transition_applied": False,
                    "reset_applied": False,
                    "rollback_executed": False,
                }
            )
            return 1 if preflight.blocked else 0

        async with get_db_session() as session:
            result = await apply_reset_transition(
                session,
                authorization,
                activation_journal_path=args.activation_journal_path,
                authorization_journal_path=args.authorization_journal_path,
                applier_operator_name=args.operator,
                reason=args.reason or f"P9I apply of {authorization.authorization_id}",
                now=now,
                apply_manifest_path=args.apply_manifest_path,
            )
        evidence = result.evidence
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_reset_transition_apply_json(evidence),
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
                render_reset_transition_apply_markdown(evidence), encoding="utf-8"
            )
        _emit(
            {
                "mode": "apply",
                "apply_id": evidence.apply_id,
                "status": evidence.status.value,
                "authorization_id": evidence.authorization_id,
                "applied_transition_id": evidence.applied_transition_id,
                "resulting_activation_state": (
                    evidence.resulting_activation_state.value
                    if evidence.resulting_activation_state
                    else None
                ),
                "resulting_output_mode": (
                    evidence.resulting_output_mode.value
                    if evidence.resulting_output_mode
                    else None
                ),
                "transition_applied": evidence.transition_applied,
                "reset_applied": evidence.reset_applied,
                "rollback_executed": False,
                "ranking_replacement_blocked": True,
                "reason_codes": evidence.reason_codes,
            }
        )
        return _EXIT[evidence.status]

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
