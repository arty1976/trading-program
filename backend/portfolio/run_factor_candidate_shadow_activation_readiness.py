"""P9Q CLI for DRY_RUN_ARMED shadow-activation readiness."""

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
from backend.portfolio.factor_candidate_arm_dry_run_transition_repository import (
    ArmDryRunTransitionRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateEvidence,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_contracts import (
    build_shadow_activation_readiness_evidence,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_export import (
    export_stored_shadow_activation_readiness_json,
    render_stored_shadow_activation_readiness_markdown,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_models import (
    ShadowActivationReadinessStatus,
)
from backend.portfolio.factor_candidate_shadow_activation_readiness_repository import (
    ShadowActivationReadinessRepository,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READY_CANDIDATE: 0,
    ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_BLOCKED: 1,
    ShadowActivationReadinessStatus.SHADOW_ACTIVATION_READINESS_DISPUTED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9Q DRY_RUN_ARMED shadow activation readiness gate"
    )
    sub = parser.add_subparsers(dest="command")

    record = sub.add_parser("record")
    record.add_argument("--apply-id", required=True)
    record.add_argument("--activation-journal-path", required=True)
    record.add_argument("--current-source-gate-json")

    status = sub.add_parser("status")
    status.add_argument("readiness_id")
    status.add_argument("--activation-journal-path", required=True)
    status.add_argument("--current-source-gate-json")

    review = sub.add_parser("review")
    review.add_argument("readiness_id")
    review.add_argument("--decision", choices=["ACK", "DISPUTE"], required=True)
    review.add_argument("--operator", required=True)
    review.add_argument("--reason", required=True)
    review.add_argument("--activation-journal-path")

    export = sub.add_parser("export")
    export.add_argument("readiness_id")
    export.add_argument("--activation-journal-path", required=True)
    export.add_argument("--current-source-gate-json")
    export.add_argument("--output-json")
    export.add_argument("--output-md")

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
            "network",
            "mismatch",
            "conflict",
            "not_aware",
            "no_execution",
            "lineage",
        )
    ):
        return 4
    return 3


def _source_gate(path: str | None) -> CandidateRankingRolloutGateEvidence | None:
    if not path:
        return None
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    payload = document.get("candidate_ranking_rollout_gate", document)
    return CandidateRankingRolloutGateEvidence.model_validate(payload)


def _summarize(stored) -> dict[str, Any]:
    evidence = stored.evidence
    return {
        "readiness_id": evidence.readiness_id,
        "recorded_status": evidence.readiness_status.value,
        "derived_status": stored.evidence_status.value,
        "shadow_activation_ready_candidate": (
            evidence.shadow_activation_ready_candidate
        ),
        "arm_dry_run_apply_id": evidence.arm_dry_run_apply_id,
        "arm_dry_run_close_status": evidence.arm_dry_run_close_status.value,
        "authorization_valid_at_apply": evidence.authorization_valid_at_apply,
        "authorization_currently_expired": evidence.authorization_currently_expired,
        "authorization_expired_after_apply": (
            evidence.authorization_expired_after_apply
        ),
        "authorization_revoked_before_apply": (
            evidence.authorization_revoked_before_apply
        ),
        "authorization_revoked_after_apply": (
            evidence.authorization_revoked_after_apply
        ),
        "observed_activation_state": evidence.observed_activation_state.value,
        "observed_output_mode": evidence.observed_output_mode.value,
        "observed_activation_head": evidence.observed_activation_head,
        "source_gate_verified": evidence.source_gate_verified,
        "proposed_action": evidence.proposed_action.value,
        "activate_shadow_applied": False,
        "shadow_activated": False,
        "order_oms_kis_broker_network_calls": 0,
        "reason_codes": list(evidence.reason_codes),
    }


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        if args.command == "record":
            live_lineage = read_ranking_activation_journal(args.activation_journal_path)
            current_gate = _source_gate(args.current_source_gate_json)
            async with get_db_session() as session:
                stored_arm = await ArmDryRunTransitionRepository(session).get_apply(
                    args.apply_id, now=now
                )
                if stored_arm is None:
                    _emit({"status": "NOT_FOUND", "missing_source": "P9O"})
                    return 2
                stored_auth = await NewRolloutStartAuthorizationRepository(
                    session
                ).get_authorization(stored_arm.evidence.authorization_id, now=now)
                if stored_auth is None:
                    _emit({"status": "NOT_FOUND", "missing_source": "P9P"})
                    return 2
                evidence, lineage = build_shadow_activation_readiness_evidence(
                    stored_arm,
                    stored_auth,
                    live_lineage,
                    evaluated_at=now,
                    generated_at=now,
                    current_source_gate=current_gate,
                )
                receipt = await ShadowActivationReadinessRepository(
                    session
                ).record_shadow_activation_readiness(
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
                    "activate_shadow_applied": False,
                    "shadow_activated": False,
                }
            )
            return 0

        if args.command == "review":
            live_lineage = (
                read_ranking_activation_journal(args.activation_journal_path)
                if args.activation_journal_path
                else None
            )
            async with get_db_session() as session:
                review = await ShadowActivationReadinessRepository(
                    session
                ).record_shadow_activation_readiness_review(
                    args.readiness_id,
                    operator_name=args.operator,
                    decision=args.decision,
                    reason=args.reason,
                    now=now,
                    live_activation_lineage=live_lineage,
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

        if args.command in {"status", "export"}:
            live_lineage = read_ranking_activation_journal(args.activation_journal_path)
            current_gate = _source_gate(args.current_source_gate_json)
            async with get_db_session() as session:
                stored = await ShadowActivationReadinessRepository(
                    session
                ).get_shadow_activation_readiness(
                    args.readiness_id,
                    now=now,
                    live_activation_lineage=live_lineage,
                    current_source_gate=current_gate,
                )
            if stored is None:
                _emit({"status": "NOT_FOUND", "readiness_id": args.readiness_id})
                return 2
            if args.command == "export":
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_shadow_activation_readiness_json(stored),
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
                        render_stored_shadow_activation_readiness_markdown(stored),
                        encoding="utf-8",
                    )
            _emit(_summarize(stored))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P9Q_NO_ACTION",
                "reason": "specify record, status, review, or export",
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
