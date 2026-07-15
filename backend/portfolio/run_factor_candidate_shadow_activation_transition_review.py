"""P9T CLI: persist and audit the P9S ACTIVATE_SHADOW transition apply.

Audit only. This CLI never calls the P8U machine, never appends the P8U activation
journal or the P9R SHAA journal, and never mutates a source evidence row.
"""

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
from backend.portfolio.factor_candidate_activate_shadow_transition_models import (
    ShadowActivationTransitionApplyEvidence,
)
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    ranking_activation_p8t_gate_from_document,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_authorization_manifest import (
    read_shadow_activation_authorization_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_export import (
    export_stored_shadow_activation_transition_json,
    render_stored_shadow_activation_transition_markdown,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_persistence_models import (
    ShadowActivationTransitionPersistenceStatus,
    ShadowActivationTransitionReviewDecision,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)


EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_NOT_FOUND = 2
EXIT_RUNTIME = 3
EXIT_UNSAFE = 4

_EXIT = {
    ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_TRANSITION_CLOSED: (
        EXIT_OK
    ),
    ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_BLOCKED: (
        EXIT_BLOCKED
    ),
    ShadowActivationTransitionPersistenceStatus.SHADOW_ACTIVATION_CLOSE_DISPUTED: (
        EXIT_BLOCKED
    ),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9T ACTIVATE_SHADOW transition persistence review (audit only)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser("record", help="Persist a P9S SATE apply")
    record.add_argument("--apply-json", required=True, help="P9S SATE document")
    record.add_argument(
        "--activation-journal-path", required=True, help="P8U journal through the apply"
    )
    record.add_argument(
        "--authorization-journal-path", required=True, help="Complete P9R SHAA journal"
    )
    record.add_argument("--source-gate-json", required=True, help="P8T gate at apply")
    record.add_argument("--now", required=True)
    record.add_argument("--json", action="store_true")

    status = subparsers.add_parser("status", help="Replay and derive the close status")
    status.add_argument("--apply-id", required=True)
    status.add_argument(
        "--live-activation-journal-path",
        help="Optional current live P8U journal for live-state derivation",
    )
    status.add_argument("--now", required=True)
    status.add_argument("--json", action="store_true")

    review = subparsers.add_parser("review", help="Record an ACK or DISPUTE")
    review.add_argument("--apply-id", required=True)
    review.add_argument("--decision", required=True, choices=["ACK", "DISPUTE"])
    review.add_argument("--reviewer-principal", required=True)
    review.add_argument("--reason", required=True)
    review.add_argument("--live-activation-journal-path")
    review.add_argument("--now", required=True)
    review.add_argument("--json", action="store_true")

    export = subparsers.add_parser("export", help="Secret-safe JSON / Markdown")
    export.add_argument("--apply-id", required=True)
    export.add_argument("--live-activation-journal-path")
    export.add_argument("--now", required=True)
    export.add_argument("--output-json")
    export.add_argument("--output-md")
    export.add_argument("--json", action="store_true")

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


def _resolve_now(raw: str) -> datetime:
    value = datetime.fromisoformat(raw)
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("P9T_NOW_NOT_AWARE")
    return value


def _load_json(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _live_lineage(path: str | None):
    if not path:
        return None
    return read_ranking_activation_journal(path)


def _summary(stored) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "apply_id": evidence.apply_id,
        "historical_apply_status": evidence.status.value,
        "close_status": stored.evidence_status.value,
        "governance_mode": evidence.governance_mode.value,
        "one_real_operator": True,
        "second_operator_required": False,
        "co_operator_present": False,
        "designated_operator_principal_id": evidence.designated_operator_principal_id,
        "initiate_action_id": evidence.initiate_action_id,
        "confirm_action_id": evidence.confirm_action_id,
        "governance_proof_fingerprint": evidence.governance_proof_fingerprint,
        "applied_transition_id": evidence.applied_transition_id,
        "readiness_current_status": (
            stored.readiness_current_status.value
            if stored.readiness_current_status
            else None
        ),
        "revoked_after_apply": stored.authorization.revoked_after_apply,
        "authorization_expired_after_apply": (
            stored.authorization.authorization_expired_after_apply
        ),
        "current_activation_state": (
            stored.live.current_activation_state.value
            if stored.live.current_activation_state
            else None
        ),
        "current_activation_head": stored.live.current_activation_head,
        "applied_transition_is_current_head": (
            stored.live.applied_transition_is_current_head
        ),
        "shadow_currently_active": stored.live.shadow_currently_active,
        "adopted_ranking_authoritative": False,
        "ranking_replacement_blocked": True,
        "p8u_journal_appended": False,
        "order_oms_kis_network_calls": 0,
    }


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _resolve_now(args.now)
    except Exception as exc:
        _emit({"error": "P9T_NOW_NOT_AWARE", "reason": str(exc)[:120]})
        return EXIT_RUNTIME

    try:
        async with get_db_session() as session:
            repository = ShadowActivationTransitionRepository(session)

            if args.command == "record":
                document = _load_json(args.apply_json)
                evidence = ShadowActivationTransitionApplyEvidence.model_validate(
                    document.get("activate_shadow_transition_apply", document)
                )
                receipt = await repository.record_shadow_activation_transition_apply(
                    evidence,
                    transition_lineage=read_ranking_activation_journal(
                        args.activation_journal_path
                    ),
                    authorization_lineage=(
                        read_shadow_activation_authorization_journal(
                            args.authorization_journal_path
                        )
                    ),
                    source_gate=ranking_activation_p8t_gate_from_document(
                        _load_json(args.source_gate_json)
                    ),
                    now=now,
                )
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "p8u_machine_called": False,
                        "p8u_journal_appended": False,
                        "shaa_journal_appended": False,
                    }
                )
                return EXIT_OK

            live = _live_lineage(getattr(args, "live_activation_journal_path", None))

            if args.command == "review":
                await repository.record_shadow_activation_transition_review(
                    args.apply_id,
                    reviewer_principal_id=args.reviewer_principal,
                    decision=ShadowActivationTransitionReviewDecision(args.decision),
                    reason=args.reason,
                    now=now,
                    live_activation_lineage=live,
                )
                stored = await repository.get_shadow_activation_transition_apply(
                    args.apply_id, now=now, live_activation_lineage=live
                )
                if stored is None:
                    _emit({"status": "NOT_FOUND", "apply_id": args.apply_id})
                    return EXIT_NOT_FOUND
                _emit({"decision": args.decision, **_summary(stored)})
                return EXIT_OK

            stored = await repository.get_shadow_activation_transition_apply(
                args.apply_id, now=now, live_activation_lineage=live
            )
            if stored is None:
                _emit({"status": "NOT_FOUND", "apply_id": args.apply_id})
                return EXIT_NOT_FOUND

            if args.command == "export":
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_shadow_activation_transition_json(stored),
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
                        render_stored_shadow_activation_transition_markdown(stored),
                        encoding="utf-8",
                    )

            _emit(_summary(stored))
            return _EXIT[stored.evidence_status]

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
