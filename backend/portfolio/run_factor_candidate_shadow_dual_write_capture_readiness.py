"""P9U CLI: evaluate and persist the SHADOW_ACTIVE dual-write capture readiness gate.

Readiness only. This CLI never calls the P8U machine, never appends the P8U activation
journal or the P9R SHAA journal, never runs P8V/P8W capture, and never mutates a source
evidence row. It fresh-reads the P9T close, independently replays the live P8U journal,
validates the capture prerequisites read-only, and records capture-readiness evidence.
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
from backend.portfolio.factor_candidate_ranking_activation_contracts import (
    ranking_activation_p8t_gate_from_document,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_activation_transition_repository import (
    ShadowActivationTransitionRepository,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_contracts import (
    build_dual_write_capture_readiness_evidence,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_export import (
    export_stored_shadow_dual_write_capture_readiness_json,
    render_stored_shadow_dual_write_capture_readiness_markdown,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    ShadowDualWriteCaptureReadinessReviewDecision,
    ShadowDualWriteCaptureReadinessStatus,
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
    ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READY_CANDIDATE: EXIT_OK,
    ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_BLOCKED: (
        EXIT_BLOCKED
    ),
    ShadowDualWriteCaptureReadinessStatus.DUAL_WRITE_CAPTURE_READINESS_DISPUTED: (
        EXIT_BLOCKED
    ),
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9U SHADOW_ACTIVE dual-write capture readiness gate (readiness only)"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    record = subparsers.add_parser("record", help="Evaluate and persist readiness")
    record.add_argument("--apply-id", required=True, help="P9S SATE apply id")
    record.add_argument(
        "--live-activation-journal-path",
        required=True,
        help="Current live P8U journal for live-state replay",
    )
    record.add_argument(
        "--prerequisites-json", required=True, help="P8V/P8W capture prerequisites"
    )
    record.add_argument("--source-gate-json", help="Optional current P8T gate document")
    record.add_argument("--now", required=True)
    record.add_argument("--json", action="store_true")

    status = subparsers.add_parser("status", help="Replay and derive current status")
    status.add_argument("--readiness-id", required=True)
    status.add_argument("--live-activation-journal-path")
    status.add_argument("--prerequisites-json")
    status.add_argument("--now", required=True)
    status.add_argument("--json", action="store_true")

    review = subparsers.add_parser("review", help="Record an ACK or DISPUTE")
    review.add_argument("--readiness-id", required=True)
    review.add_argument("--decision", required=True, choices=["ACK", "DISPUTE"])
    review.add_argument("--operator-principal", required=True)
    review.add_argument("--reason", required=True)
    review.add_argument("--live-activation-journal-path")
    review.add_argument("--prerequisites-json")
    review.add_argument("--now", required=True)
    review.add_argument("--json", action="store_true")

    export = subparsers.add_parser("export", help="Secret-safe JSON / Markdown")
    export.add_argument("--readiness-id", required=True)
    export.add_argument("--live-activation-journal-path")
    export.add_argument("--prerequisites-json")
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
        raise ValueError("P9U_NOW_NOT_AWARE")
    return value


def _load_json(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _live_lineage(path: str | None):
    if not path:
        return None
    return read_ranking_activation_journal(path)


def _prerequisites(path: str | None) -> DualWriteCapturePrerequisites | None:
    if not path:
        return None
    return DualWriteCapturePrerequisites.model_validate(_load_json(path))


def _summary(stored) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "readiness_id": evidence.readiness_id,
        "readiness_status": stored.evidence_status.value,
        "governance_mode": evidence.governance_mode,
        "one_real_operator": True,
        "second_operator_required": False,
        "shadow_activation_apply_id": evidence.shadow_activation_apply_id,
        "shadow_activation_close_status": (
            stored.source_close_status or evidence.shadow_activation_close_status
        ),
        "shadow_activation_transition_id": evidence.shadow_activation_transition_id,
        "observed_activation_state": (
            evidence.observed_activation_state.value
            if evidence.observed_activation_state
            else None
        ),
        "observed_activation_head": evidence.observed_activation_head,
        "applied_transition_is_current_head": (
            evidence.applied_transition_is_current_head
        ),
        "shadow_currently_active": evidence.shadow_currently_active,
        "capture_contract_verified": evidence.capture_contract_verified,
        "capture_policy_verified": evidence.capture_policy_verified,
        "capture_readiness_candidate": evidence.capture_readiness_candidate,
        "capture_authorized": False,
        "capture_started": False,
        "adopted_ranking_authoritative": False,
        "order_oms_kis_network_calls": 0,
    }


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _resolve_now(args.now)
    except Exception as exc:
        _emit({"error": "P9U_NOW_NOT_AWARE", "reason": str(exc)[:120]})
        return EXIT_RUNTIME

    try:
        async with get_db_session() as session:
            repository = ShadowDualWriteCaptureReadinessRepository(session)

            if args.command == "record":
                live = read_ranking_activation_journal(
                    args.live_activation_journal_path
                )
                prerequisites = _prerequisites(args.prerequisites_json)
                current_gate = (
                    ranking_activation_p8t_gate_from_document(
                        _load_json(args.source_gate_json)
                    )
                    if args.source_gate_json
                    else None
                )
                stored_p9t = await ShadowActivationTransitionRepository(
                    session
                ).get_shadow_activation_transition_apply(
                    args.apply_id, now=now, live_activation_lineage=live
                )
                if stored_p9t is None:
                    _emit({"status": "NOT_FOUND", "apply_id": args.apply_id})
                    return EXIT_NOT_FOUND
                evidence, lineage = build_dual_write_capture_readiness_evidence(
                    stored_p9t,
                    prerequisites,
                    evaluated_at=now,
                    generated_at=now,
                    current_source_gate=current_gate,
                )
                receipt = (
                    await repository.record_shadow_dual_write_capture_readiness(
                        evidence, lineage=lineage, now=now
                    )
                )
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "p8u_machine_called": False,
                        "p8u_journal_appended": False,
                        "shaa_journal_appended": False,
                        "p8v_called": False,
                        "p8w_called": False,
                    }
                )
                return _EXIT.get(evidence.readiness_status, EXIT_BLOCKED)

            live = _live_lineage(getattr(args, "live_activation_journal_path", None))
            prerequisites = _prerequisites(
                getattr(args, "prerequisites_json", None)
            )

            if args.command == "review":
                await repository.record_shadow_dual_write_capture_readiness_review(
                    args.readiness_id,
                    operator_principal_id=args.operator_principal,
                    decision=ShadowDualWriteCaptureReadinessReviewDecision(
                        args.decision
                    ),
                    reason=args.reason,
                    now=now,
                    live_activation_lineage=live,
                    prerequisites=prerequisites,
                )
                stored = await repository.get_shadow_dual_write_capture_readiness(
                    args.readiness_id,
                    now=now,
                    live_activation_lineage=live,
                    prerequisites=prerequisites,
                )
                if stored is None:
                    _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
                    return EXIT_NOT_FOUND
                _emit({"decision": args.decision, **_summary(stored)})
                return EXIT_OK

            stored = await repository.get_shadow_dual_write_capture_readiness(
                args.readiness_id,
                now=now,
                live_activation_lineage=live,
                prerequisites=prerequisites,
            )
            if stored is None:
                _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
                return EXIT_NOT_FOUND

            if args.command == "export":
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_shadow_dual_write_capture_readiness_json(
                                stored
                            ),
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
                        render_stored_shadow_dual_write_capture_readiness_markdown(
                            stored
                        ),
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
