"""P9F CLI for rollback authorization persistence review (no submit, no apply)."""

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

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    read_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_contracts import (
    assert_rollback_authorization_payload_safe,
)
from backend.portfolio.factor_candidate_rollback_authorization_manifest import (
    read_rollback_authorization_journal,
)
from backend.portfolio.factor_candidate_rollback_authorization_models import (
    RequestRollbackAuthorizationEvidence,
)
from backend.portfolio.factor_candidate_rollback_authorization_persistence_export import (
    export_stored_rollback_authorization_json,
    render_stored_rollback_authorization_markdown,
)
from backend.portfolio.factor_candidate_rollback_authorization_persistence_models import (
    RollbackAuthorizationPersistenceStatus,
)
from backend.portfolio.factor_candidate_rollback_authorization_repository import (
    RollbackAuthorizationRepository,
)
from backend.db import get_db_session


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    RollbackAuthorizationPersistenceStatus.AUTHORIZATION_ACTIVE: 0,
    RollbackAuthorizationPersistenceStatus.AUTHORIZATION_REVOKED: 1,
    RollbackAuthorizationPersistenceStatus.AUTHORIZATION_EXPIRED: 1,
    RollbackAuthorizationPersistenceStatus.AUTHORIZATION_NOT_GRANTED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9F rollback authorization persistence review"
    )
    parser.add_argument("--record", help="Record P8Z authorization evidence from JSON")
    parser.add_argument("--journal-path", help="P8Z RBAA authorization journal")
    parser.add_argument("--activation-journal-path", help="P8U journal (CRAT lineage)")
    parser.add_argument("--status", help="Query status by authorization_id")
    parser.add_argument("--export", help="Export by authorization_id")
    parser.add_argument(
        "--revoked", action="store_true", help="List authorizations revoked after evidence"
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


def _load(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_rollback_authorization_payload_safe(value)
    return value


def _summarize(stored) -> dict[str, Any]:
    evidence = stored.evidence
    snapshot = stored.snapshot
    return {
        "authorization_id": evidence.authorization_id,
        "source_status": evidence.status.value,
        "evidence_status": stored.evidence_status.value,
        "candidate_id": evidence.candidate_id,
        "summary_id": evidence.summary_id,
        "activation_transition_id": evidence.activation_transition_id,
        "activation_binding_verified": evidence.activation_binding_verified,
        "approval_count": evidence.approval_count,
        "required_approval_count": evidence.required_approval_count,
        "evidence_action_count": snapshot.evidence_action_count,
        "total_action_count": snapshot.total_action_count,
        "post_evidence_action_count": snapshot.post_evidence_action_count,
        "revoked_after_evidence": snapshot.revoked_after_evidence,
        "revoking_action": (
            snapshot.revoking_action.value if snapshot.revoking_action else None
        ),
        "revoking_operator_name": snapshot.revoking_operator_name,
        "activation_lineage_length": len(stored.activation_lineage),
        "transition_applied": False,
        "rollback_executed": False,
        "ranking_replacement_blocked": True,
    }


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        if args.record:
            if not args.journal_path or not args.activation_journal_path:
                _emit({"error": "P9F_BOTH_JOURNALS_REQUIRED"})
                return 3
            document = _load(args.record)
            evidence_payload = (
                document.get("request_rollback_authorization", document)
                if isinstance(document, dict)
                else document
            )
            evidence = RequestRollbackAuthorizationEvidence.model_validate(evidence_payload)
            actions = read_rollback_authorization_journal(args.journal_path)
            activation_lineage = read_ranking_activation_journal(
                args.activation_journal_path
            )
            async with get_db_session() as session:
                receipt = await RollbackAuthorizationRepository(session).record_authorization(
                    evidence,
                    actions=actions,
                    activation_lineage=activation_lineage,
                    now=now,
                )
                await session.commit()
            _emit(
                {
                    "action": "record",
                    "authorization_id": receipt.authorization_id,
                    "source_status": receipt.source_status,
                    "action_row_count": receipt.action_row_count,
                    "activation_lineage_row_count": receipt.activation_lineage_row_count,
                    "evidence_action_count": receipt.evidence_action_count,
                    "stored": receipt.stored,
                    "idempotent": receipt.idempotent,
                    "transition_applied": False,
                    "rollback_executed": False,
                }
            )
            return 0

        if args.revoked:
            async with get_db_session() as session:
                stored = await RollbackAuthorizationRepository(
                    session
                ).list_revoked_authorizations(now=now)
            _emit(
                {
                    "action": "revoked",
                    "count": len(stored),
                    "authorizations": [_summarize(item) for item in stored],
                }
            )
            return 0 if not stored else 1

        if args.status or args.export:
            authorization_id = args.status or args.export
            async with get_db_session() as session:
                stored = await RollbackAuthorizationRepository(session).get_authorization(
                    authorization_id, now=now
                )
            if stored is None:
                _emit({"status": "NOT_FOUND", "authorization_id": authorization_id})
                return 2
            if args.export:
                if args.output_json:
                    target = Path(args.output_json)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(
                        json.dumps(
                            export_stored_rollback_authorization_json(stored),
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
                        render_stored_rollback_authorization_markdown(stored),
                        encoding="utf-8",
                    )
            _emit(_summarize(stored))
            return _EXIT[stored.evidence_status]

        _emit(
            {
                "error": "P9F_NO_ACTION",
                "reason": "specify --record, --status, --export, or --revoked",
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
