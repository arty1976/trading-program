"""P9P CLI for P9M new-rollout start authorization persistence review."""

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
from backend.portfolio.factor_candidate_new_rollout_readiness_repository import (
    NewRolloutReadinessRepository,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_contracts import (
    assert_new_rollout_start_authorization_payload_safe,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_manifest import (
    read_new_rollout_start_authorization_journal,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_models import (
    NewRolloutStartAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_export import (
    export_stored_new_rollout_start_authorization_json,
    render_stored_new_rollout_start_authorization_markdown,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_persistence_models import (
    NewRolloutStartAuthorizationPersistenceStatus,
)
from backend.portfolio.factor_candidate_new_rollout_start_authorization_repository import (
    NewRolloutStartAuthorizationRepository,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE: 0,
    NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_REVOKED: 1,
    NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_EXPIRED: 1,
    NewRolloutStartAuthorizationPersistenceStatus.AUTHORIZATION_NOT_GRANTED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9P new-rollout start authorization persistence review"
    )
    sub = parser.add_subparsers(dest="command")

    record = sub.add_parser("record")
    record.add_argument("evidence")
    record.add_argument("--journal-path", required=True)
    record.add_argument("--activation-journal-path", required=True)

    status = sub.add_parser("status")
    status.add_argument("authorization_id")

    export = sub.add_parser("export")
    export.add_argument("authorization_id")
    export.add_argument("--output-json")
    export.add_argument("--output-md")

    sub.add_parser("list-revoked")

    # Compatibility with the P9K-style flag interface used by older tests.
    parser.add_argument("--record")
    parser.add_argument("--journal-path")
    parser.add_argument("--activation-journal-path")
    parser.add_argument("--status")
    parser.add_argument("--export")
    parser.add_argument("--revoked", action="store_true")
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
            "kis",
            "network",
        )
    ):
        return 4
    return 3


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_new_rollout_start_authorization_payload_safe(value)
    return value


def _summarize(stored) -> dict[str, Any]:
    evidence = stored.evidence
    snapshot = stored.snapshot
    consumption = stored.consumption
    return {
        "authorization_id": evidence.authorization_id,
        "source_status": evidence.status.value,
        "evidence_status": stored.evidence_status.value,
        "readiness_id": evidence.readiness_id,
        "readiness_current_status": stored.readiness_current_status,
        "reset_apply_id": evidence.reset_apply_id,
        "reset_authorization_id": evidence.reset_authorization_id,
        "rollback_close_id": evidence.rollback_close_id,
        "confirm_authorization_id": evidence.confirm_authorization_id,
        "confirm_candidate_id": evidence.confirm_candidate_id,
        "rollback_apply_id": evidence.rollback_apply_id,
        "request_authorization_id": evidence.request_authorization_id,
        "summary_id": evidence.summary_id,
        "reset_transition_id": evidence.reset_transition_id,
        "confirm_transition_id": evidence.confirm_transition_id,
        "approval_count": evidence.approval_count,
        "required_approvals": evidence.required_approvals,
        "snapshot_prefix_length": snapshot.snapshot_prefix_length,
        "total_action_count": snapshot.total_action_count,
        "post_evidence_action_count": snapshot.post_evidence_action_count,
        "revoked_after_evidence": snapshot.revoked_after_evidence,
        "revoking_action": (
            snapshot.revoking_action_type.value
            if snapshot.revoking_action_type
            else None
        ),
        "revoking_operator_name": snapshot.revoking_operator_name,
        "consumed_by_arm_dry_run_apply": consumption.consumed_by_arm_dry_run_apply,
        "consumed_apply_id": consumption.consumed_apply_id,
        "authorization_valid_at_apply": consumption.authorization_valid_at_apply,
        "transition_applied": False,
        "arm_dry_run_applied": False,
        "dry_run_armed": False,
        "shadow_activated": False,
        "ranking_replacement_blocked": True,
        "order_oms_kis_network_calls": 0,
    }


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    command = args.command
    try:
        if command == "record" or args.record:
            evidence_path = args.evidence if command == "record" else args.record
            journal_path = args.journal_path
            activation_journal_path = args.activation_journal_path
            if not journal_path or not activation_journal_path:
                _emit({"error": "P9P_BOTH_JOURNALS_REQUIRED"})
                return 3
            document = _load(evidence_path)
            evidence_payload = (
                document.get("new_rollout_start_authorization", document)
                if isinstance(document, dict)
                else document
            )
            evidence = NewRolloutStartAuthorizationEvidence.model_validate(
                evidence_payload
            )
            actions = read_new_rollout_start_authorization_journal(journal_path)
            activation_lineage = _authorization_time_lineage(
                read_ranking_activation_journal(activation_journal_path),
                evidence.reset_transition_id,
            )
            async with get_db_session() as session:
                stored_readiness = await NewRolloutReadinessRepository(
                    session
                ).get_readiness(evidence.readiness_id, now=evidence.evaluated_at)
                if stored_readiness is None:
                    _emit(
                        {"status": "NOT_FOUND", "readiness_id": evidence.readiness_id}
                    )
                    return 2
                consumed_applies = await ArmDryRunTransitionRepository(
                    session
                ).list_applies_for_authorization(evidence.authorization_id, now=now)
                receipt = await NewRolloutStartAuthorizationRepository(
                    session
                ).record_authorization(
                    evidence,
                    actions=actions,
                    activation_lineage=activation_lineage,
                    stored_readiness=stored_readiness,
                    consumed_applies=consumed_applies,
                    now=now,
                )
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "authorization_id": receipt.authorization_id,
                    "source_status": receipt.source_status,
                    "action_row_count": receipt.action_row_count,
                    "appended_action_count": receipt.appended_action_count,
                    "activation_lineage_row_count": (
                        receipt.activation_lineage_row_count
                    ),
                    "snapshot_prefix_length": receipt.snapshot_prefix_length,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "transition_applied": False,
                    "arm_dry_run_applied": False,
                    "dry_run_armed": False,
                }
            )
            return 0

        if command == "list-revoked" or args.revoked:
            async with get_db_session() as session:
                stored = await NewRolloutStartAuthorizationRepository(
                    session
                ).list_revoked_authorizations(now=now)
            _emit(
                {
                    "action": "list-revoked",
                    "count": len(stored),
                    "authorizations": [_summarize(item) for item in stored],
                }
            )
            return 0 if not stored else 1

        authorization_id = None
        export_requested = False
        if command == "status":
            authorization_id = args.authorization_id
        elif command == "export":
            authorization_id = args.authorization_id
            export_requested = True
        elif args.status or args.export:
            authorization_id = args.status or args.export
            export_requested = bool(args.export)

        if authorization_id:
            async with get_db_session() as session:
                stored = await NewRolloutStartAuthorizationRepository(
                    session
                ).get_authorization(authorization_id, now=now)
            if stored is None:
                _emit({"status": "NOT_FOUND", "authorization_id": authorization_id})
                return 2
            if export_requested:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_new_rollout_start_authorization_json(stored),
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
                        render_stored_new_rollout_start_authorization_markdown(stored),
                        encoding="utf-8",
                    )
            _emit(_summarize(stored))
            if stored.consumption.authorization_valid_at_apply:
                return 0
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P9P_NO_ACTION",
                "reason": "specify record, status, export, or list-revoked",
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


def _authorization_time_lineage(lineage: list, reset_transition_id: str | None) -> list:
    if reset_transition_id is None:
        return lineage
    for index, transition in enumerate(lineage):
        if transition.transition_id == reset_transition_id:
            return lineage[: index + 1]
    return lineage


if __name__ == "__main__":
    main()
