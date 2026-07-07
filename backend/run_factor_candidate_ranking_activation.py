"""P8U CLI for the no-replacement candidate-ranking rollout activation machine."""

from __future__ import annotations

import argparse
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

from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    assert_ranking_activation_payload_safe,
    ranking_activation_p8t_gate_from_document,
)
from backend.portfolio.factor_candidate_ranking_activation_export import (
    export_ranking_activation_state_json,
    export_ranking_activation_transition_json,
    render_ranking_activation_markdown,
)
from backend.portfolio.factor_candidate_ranking_activation_machine import (
    build_ranking_activation_transition,
    make_ranking_activation_operator_action,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    append_ranking_activation_transition,
    read_ranking_activation_journal,
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_activation_models import (
    RankingActivationAction,
)


KST = ZoneInfo("Asia/Seoul")

_BLOCKED_MARKERS = (
    "p8u_invalid_transition",
    "p8u_gate_binding_mismatch",
    "p8u_journal_chain_broken",
    "p8u_journal_idempotency_conflict",
)
_NOT_READY_MARKERS = (
    "p8u_source_gate_not_ready",
    "p8u_source_gate_required",
    "p8u_final_activation_dual_operator_required",
    "p8u_operator_action_mismatch",
)
_UNSAFE_MARKERS = (
    "unsafe",
    "secret",
    "token",
    "raw",
    "account",
    "hashkey",
    "tr_id",
    "broker_order_id",
    "submitted",
    "order_endpoint",
    "no_submit",
    "forbidden",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "P8U candidate-ranking rollout activation state machine "
            "(dry-run / dual-write shadow only, no candidate selection replacement)"
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)

    transition = sub.add_parser("transition", help="apply one state transition")
    transition.add_argument("--journal-path", required=True)
    transition.add_argument(
        "--action",
        required=True,
        choices=[item.value for item in RankingActivationAction],
    )
    transition.add_argument("--operator-name", required=True)
    transition.add_argument("--operator-reason", required=True)
    transition.add_argument("--co-operator-name")
    transition.add_argument("--co-operator-reason")
    transition.add_argument("--p8t-gate-json")
    transition.add_argument("--output-json")
    transition.add_argument("--output-md")
    transition.add_argument("--json", action="store_true")

    status = sub.add_parser("status", help="replay the journal to the current state")
    status.add_argument("--journal-path", required=True)
    status.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8U_JSON_OBJECT_REQUIRED")
    assert_ranking_activation_payload_safe(document)
    return document


def _write(path: str, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in _UNSAFE_MARKERS):
        return 4
    if any(marker in message for marker in _BLOCKED_MARKERS):
        return 1
    if any(marker in message for marker in _NOT_READY_MARKERS):
        return 2
    return 3


def _run_transition(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    action = RankingActivationAction(args.action)
    operator_action = make_ranking_activation_operator_action(
        action,
        operator_name=args.operator_name,
        reason=args.operator_reason,
        approved_at=now,
    )
    co_operator_action = None
    if args.co_operator_name:
        co_operator_action = make_ranking_activation_operator_action(
            action,
            operator_name=args.co_operator_name,
            reason=args.co_operator_reason or args.operator_reason,
            approved_at=now,
        )
    p8t_gate = (
        ranking_activation_p8t_gate_from_document(_load(args.p8t_gate_json))
        if args.p8t_gate_json
        else None
    )
    transitions = read_ranking_activation_journal(args.journal_path)
    previous = transitions[-1] if transitions else None
    evidence = build_ranking_activation_transition(
        action,
        now=now,
        operator_action=operator_action,
        co_operator_action=co_operator_action,
        previous_transition=previous,
        p8t_gate=p8t_gate,
    )
    append_ranking_activation_transition(args.journal_path, evidence)
    payload = export_ranking_activation_transition_json(evidence)
    if args.output_json:
        _write(args.output_json, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    if args.output_md:
        _write(args.output_md, render_ranking_activation_markdown(evidence))
    if args.json or not (args.output_json or args.output_md):
        _emit(payload)
    return 0


def _run_status(args: argparse.Namespace) -> int:
    state = replay_ranking_activation_journal(args.journal_path)
    _emit(export_ranking_activation_state_json(state))
    return 0


def run_cli(args: argparse.Namespace) -> int:
    try:
        if args.command == "transition":
            return _run_transition(args)
        return _run_status(args)
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
