"""P9V CLI: authorize a future dual-write capture attempt without executing capture."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.factor_candidate_dual_write_capture_authorization_export import (
    export_dual_write_capture_authorization_json,
    render_dual_write_capture_authorization_markdown,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_gate import (
    evaluate_dual_write_capture_authorization,
    make_dual_write_capture_authorization_action,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_manifest import (
    append_dual_write_capture_authorization_action,
    replay_dual_write_capture_authorization_journal,
)
from backend.portfolio.factor_candidate_dual_write_capture_authorization_models import (
    DualWriteCaptureAuthorizationActionType,
    DualWriteCaptureAuthorizationPolicy,
    DualWriteCaptureAuthorizationStatus,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_repository import (
    ShadowDualWriteCaptureReadinessRepository,
)


EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_NOT_FOUND = 2
EXIT_RUNTIME = 3
EXIT_UNSAFE = 4

_EXIT = {
    DualWriteCaptureAuthorizationStatus.DUAL_WRITE_CAPTURE_AUTHORIZED: EXIT_OK,
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_AWAITING_CONFIRMATION: (
        EXIT_BLOCKED
    ),
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_PENDING: EXIT_BLOCKED,
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_REJECTED: EXIT_BLOCKED,
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_WITHDRAWN: EXIT_BLOCKED,
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_EXPIRED: EXIT_BLOCKED,
    DualWriteCaptureAuthorizationStatus.CAPTURE_AUTHORIZATION_BLOCKED: EXIT_BLOCKED,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9V dual-write capture authorization gate (authorization only)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for command in ("status", "export"):
        item = subparsers.add_parser(command, help=f"{command} authorization state")
        _add_common(item)
        if command == "export":
            item.add_argument("--output-json")
            item.add_argument("--output-md")

    action = subparsers.add_parser("action", help="Append one INITIATE/CONFIRM row")
    _add_common(action)
    action.add_argument(
        "--action", required=True, choices=[item.value for item in DualWriteCaptureAuthorizationActionType]
    )
    action.add_argument("--operator-principal", required=True)
    action.add_argument("--operator-display-name")
    action.add_argument("--reason", required=True)

    return parser


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--readiness-id", required=True, help="P9U DCRE readiness id")
    parser.add_argument("--authorization-journal-path", required=True)
    parser.add_argument("--live-activation-journal-path", required=True)
    parser.add_argument("--prerequisites-json", required=True)
    parser.add_argument("--designated-operator-principal", required=True)
    parser.add_argument("--now", required=True)
    parser.add_argument("--json", action="store_true")


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _resolve_now(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("P9V_NOW_NOT_AWARE")
    return value


def _load_json(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _policy(args: argparse.Namespace) -> DualWriteCaptureAuthorizationPolicy:
    return DualWriteCaptureAuthorizationPolicy(
        designated_operator_principal_id=args.designated_operator_principal
    )


def _summary(evidence) -> dict[str, Any]:
    return {
        "authorization_id": evidence.authorization_id,
        "authorization_status": evidence.status.value,
        "lifecycle": evidence.lifecycle.value,
        "readiness_id": evidence.readiness_id,
        "readiness_status": evidence.readiness_status,
        "single_operator_two_step": True,
        "two_person_approval": False,
        "future_p9w_may_attempt_capture": evidence.dual_write_capture_authorized,
        "p8v_called": False,
        "p8w_called": False,
        "capture_started": False,
        "capture_manifest_appended": False,
        "shadow_output_consumed": False,
        "ranking_replacement_allowed": False,
        "order_oms_kis_network_calls": 0,
    }


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in (
            "unsafe",
            "secret",
            "token",
            "forbidden",
            "mismatch",
            "drift",
            "not_aware",
            "invalid",
            "corrupt",
            "conflict",
            "broken",
            "gap",
        )
    ):
        return EXIT_UNSAFE
    return EXIT_RUNTIME


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _resolve_now(args.now)
    except Exception as exc:
        _emit({"error": "P9V_NOW_NOT_AWARE", "reason": str(exc)[:120]})
        return EXIT_RUNTIME

    try:
        live_lineage = read_ranking_activation_journal(args.live_activation_journal_path)
        prerequisites = DualWriteCapturePrerequisites.model_validate(
            _load_json(args.prerequisites_json)
        )
        policy = _policy(args)
        journal_state = replay_dual_write_capture_authorization_journal(
            args.authorization_journal_path
        )

        async with get_db_session() as session:
            stored = await ShadowDualWriteCaptureReadinessRepository(
                session
            ).get_shadow_dual_write_capture_readiness(
                args.readiness_id,
                now=now,
                live_activation_lineage=live_lineage,
                prerequisites=prerequisites,
            )
            if stored is None:
                _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
                return EXIT_NOT_FOUND

            if args.command == "action":
                action = make_dual_write_capture_authorization_action(
                    stored,
                    DualWriteCaptureAuthorizationActionType(args.action),
                    now=now,
                    operator_principal_id=args.operator_principal,
                    operator_display_name=args.operator_display_name,
                    reason=args.reason,
                    policy=policy,
                    journal_state=journal_state,
                    prerequisites=prerequisites,
                )
                append_dual_write_capture_authorization_action(
                    args.authorization_journal_path, action
                )
                journal_state = replay_dual_write_capture_authorization_journal(
                    args.authorization_journal_path
                )

            evidence = evaluate_dual_write_capture_authorization(
                stored,
                journal_state=journal_state,
                prerequisites=prerequisites,
                now=now,
                policy=policy,
            )

            if args.command == "export":
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_dual_write_capture_authorization_json(evidence),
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
                        render_dual_write_capture_authorization_markdown(evidence),
                        encoding="utf-8",
                    )

            _emit(_summary(evidence))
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
