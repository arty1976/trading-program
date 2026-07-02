"""P7J CLI for persistence, review, lifecycle status, and safe export."""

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
from backend.portfolio.kis_virtual_multirun_export import export_multirun_readiness_json, render_multirun_readiness_markdown
from backend.portfolio.kis_virtual_multirun_persistence_models import MultirunPersistenceStatus
from backend.portfolio.kis_virtual_multirun_readiness_models import KisVirtualMultirunReadinessEvidence, PaperRunReadinessInput
from backend.portfolio.kis_virtual_multirun_repository import VirtualMultirunRepository
from backend.portfolio.kis_virtual_multirun_review import summarize_multirun_readiness

KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW: 0,
    MultirunPersistenceStatus.NOT_READY: 2,
    MultirunPersistenceStatus.FAIL: 1,
    MultirunPersistenceStatus.REVOKED: 1,
    MultirunPersistenceStatus.SUPERSEDED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P7J no-submit multi-run readiness persistence and review")
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("record", "status", "review", "revoke", "supersede", "export"):
        action.add_argument(f"--{name}", action="store_true")
    parser.add_argument("--readiness-id")
    parser.add_argument("--new-readiness-id")
    parser.add_argument("--evidence-json")
    parser.add_argument("--operator")
    parser.add_argument("--decision", choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason")
    parser.add_argument("--format", choices=["json", "md"], default="json")
    parser.add_argument("--output")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    text = str(exc).lower()
    if any(marker in text for marker in ("unsafe", "forbidden", "secret")):
        return 4
    if any(marker in text for marker in ("mismatch", "conflict", "revoked", "superseded")):
        return 1
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = VirtualMultirunRepository(session)
            if args.record:
                if not args.evidence_json:
                    raise ValueError("P7J_EVIDENCE_JSON_REQUIRED")
                bundle = json.loads(Path(args.evidence_json).read_text(encoding="utf-8"))
                evidence_payload = (
                    bundle.get("readiness_evidence")
                    or bundle.get("kis_virtual_multirun_readiness")
                    or bundle.get("evidence")
                )
                evidence = KisVirtualMultirunReadinessEvidence.model_validate(
                    evidence_payload
                )
                companion_payloads = (
                    bundle.get("run_companions")
                    or bundle.get("metric_companions")
                    or bundle.get("inputs")
                    or []
                )
                companions = [
                    PaperRunReadinessInput.model_validate(item)
                    for item in companion_payloads
                ]
                receipt = await repository.record_readiness(evidence, companions, now=now)
                await session.commit()
                stored = await repository.get_readiness(evidence.readiness_id)
                _emit({**receipt.model_dump(mode="json"), "readiness_status": stored.readiness_status.value, "submitted": False, "oms_submit_attempted": False})
                return _EXIT[stored.readiness_status]
            if not args.readiness_id:
                raise ValueError("P7J_READINESS_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P7J_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(args.readiness_id, operator_name=args.operator or "", decision=args.decision, reason=args.reason or "", now=now)
                await session.commit()
                _emit({"review_id": event.review_id, "decision": event.decision.value, "readiness_id": event.readiness_id, "submitted": False})
            elif args.revoke:
                event = await repository.record_revocation(args.readiness_id, operator_name=args.operator or "", reason=args.reason or "", now=now)
                await session.commit()
                _emit({"revocation_id": event.revocation_id, "readiness_id": event.readiness_id, "submitted": False})
            elif args.supersede:
                if not args.new_readiness_id:
                    raise ValueError("P7J_NEW_READINESS_ID_REQUIRED")
                event = await repository.record_supersession(args.readiness_id, args.new_readiness_id, operator_name=args.operator or "", reason=args.reason or "", now=now)
                await session.commit()
                _emit({"supersession_id": event.supersession_id, "old_readiness_id": event.old_readiness_id, "new_readiness_id": event.new_readiness_id, "submitted": False})
            stored = await repository.get_readiness(args.readiness_id)
            if stored is None:
                raise ValueError("P7J_READINESS_NOT_FOUND")
            if args.export:
                content = render_multirun_readiness_markdown(stored) if args.format == "md" else json.dumps(export_multirun_readiness_json(stored), ensure_ascii=False, indent=2)
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_multirun_readiness(stored))
            return _EXIT[stored.readiness_status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
