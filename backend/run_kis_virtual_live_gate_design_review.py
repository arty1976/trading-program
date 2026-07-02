"""P8B CLI for live-gate design persistence, review, and safe export."""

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
from backend.portfolio.kis_virtual_live_gate_design_export import (
    export_live_gate_design_review_json,
    render_live_gate_design_review_markdown,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
)
from backend.portfolio.kis_virtual_live_gate_design_repository import (
    VirtualLiveGateDesignRepository,
)
from backend.portfolio.kis_virtual_live_gate_design_review import (
    summarize_live_gate_design,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION: 0,
    LiveGateDesignPersistenceStatus.NOT_READY: 2,
    LiveGateDesignPersistenceStatus.FAIL: 1,
    LiveGateDesignPersistenceStatus.REVOKED: 1,
    LiveGateDesignPersistenceStatus.SUPERSEDED: 1,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8B no-submit live-gate design persistence and review"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("record", "status", "review", "revoke", "supersede", "export"):
        action.add_argument(f"--{name}", action="store_true")
    parser.add_argument("--design-id")
    parser.add_argument("--new-design-id")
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
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "forbidden", "secret")):
        return 4
    if any(
        marker in message
        for marker in ("mismatch", "conflict", "revoked", "superseded")
    ):
        return 1
    return 3


def _extract_evidence(document: dict[str, Any]) -> dict[str, Any]:
    assert_operator_package_payload_safe(document)
    payload = (
        document.get("live_gate_design_evidence")
        or document.get("kis_virtual_live_gate_design")
        or document.get("evidence")
    )
    if not isinstance(payload, dict):
        raise ValueError("P8B_DESIGN_EVIDENCE_REQUIRED")
    return payload


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repository = VirtualLiveGateDesignRepository(session)
            if args.record:
                if not args.evidence_json:
                    raise ValueError("P8B_EVIDENCE_JSON_REQUIRED")
                document = json.loads(
                    Path(args.evidence_json).read_text(encoding="utf-8")
                )
                evidence = KisVirtualLiveGateDesignEvidence.model_validate(
                    _extract_evidence(document)
                )
                receipt = await repository.record_design(evidence, now=now)
                await session.commit()
                stored = await repository.get_design(evidence.design_id)
                if stored is None:
                    raise ValueError("P8B_DESIGN_NOT_FOUND_AFTER_RECORD")
                _emit(
                    {
                        **receipt.model_dump(mode="json"),
                        "design_status": stored.design_status.value,
                        "design_only": True,
                        "order_submission_allowed": False,
                        "submitted": False,
                        "oms_submit_attempted": False,
                    }
                )
                return _EXIT[stored.design_status]

            if not args.design_id:
                raise ValueError("P8B_DESIGN_ID_REQUIRED")
            if args.review:
                if not args.decision:
                    raise ValueError("P8B_REVIEW_DECISION_REQUIRED")
                event = await repository.record_review(
                    args.design_id,
                    operator_name=args.operator or "",
                    decision=args.decision,
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "review_id": event.review_id,
                        "decision": event.decision.value,
                        "design_id": event.design_id,
                        "order_submission_allowed": False,
                    }
                )
            elif args.revoke:
                event = await repository.record_revocation(
                    args.design_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "revocation_id": event.revocation_id,
                        "design_id": event.design_id,
                        "order_submission_allowed": False,
                    }
                )
            elif args.supersede:
                if not args.new_design_id:
                    raise ValueError("P8B_NEW_DESIGN_ID_REQUIRED")
                event = await repository.record_supersession(
                    args.design_id,
                    args.new_design_id,
                    operator_name=args.operator or "",
                    reason=args.reason or "",
                    now=now,
                )
                await session.commit()
                _emit(
                    {
                        "supersession_id": event.supersession_id,
                        "old_design_id": event.old_design_id,
                        "new_design_id": event.new_design_id,
                        "order_submission_allowed": False,
                    }
                )
            stored = await repository.get_design(args.design_id)
            if stored is None:
                raise ValueError("P8B_DESIGN_NOT_FOUND")
            if args.export:
                content = (
                    render_live_gate_design_review_markdown(stored)
                    if args.format == "md"
                    else json.dumps(
                        export_live_gate_design_review_json(stored),
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                if args.output:
                    Path(args.output).write_text(content + "\n", encoding="utf-8")
                else:
                    print(content)
            elif args.status:
                _emit(summarize_live_gate_design(stored))
            return _EXIT[stored.design_status]
    except Exception as exc:
        _emit(
            {
                "status": "ERROR",
                "error": type(exc).__name__,
                "reason": str(exc)[:300],
            }
        )
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
