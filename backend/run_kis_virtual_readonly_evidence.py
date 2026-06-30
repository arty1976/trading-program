"""P6I CLI: durable KIS virtual read-only evidence persistence and audit.

Records P6H smoke results (and the optional P5G portfolio snapshot) into an
append-only DB, captures operator approvals/rejections, and exports
operator-safe evidence.  No KIS order/hashkey/cash-order/OMS call is ever made.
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
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.db import get_db_session
from backend.portfolio.models import PortfolioStateSnapshot
from backend.portfolio.kis_virtual_evidence_contracts import (
    KisVirtualEvidenceContractError,
)
from backend.portfolio.kis_virtual_evidence_export import (
    KisVirtualEvidenceExportError,
    export_evidence_json,
    render_evidence_markdown,
)
from backend.portfolio.kis_virtual_evidence_models import KisVirtualReadinessOutcome
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
    KisVirtualEvidenceRepositoryError,
)
from backend.portfolio.kis_virtual_operator_review import (
    KisVirtualOperatorReviewError,
    submit_operator_review,
    summarize_operator_reviews,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult


KST = ZoneInfo("Asia/Seoul")

_READINESS_EXIT = {
    KisVirtualReadinessOutcome.READY: 0,
    KisVirtualReadinessOutcome.REJECTED: 1,
    KisVirtualReadinessOutcome.MISSING_REVIEW: 2,
    KisVirtualReadinessOutcome.UNSAFE: 4,
}

_UNSAFE_REASONS = {
    "KIS_VIRTUAL_EVIDENCE_SMOKE_UNSAFE",
    "KIS_VIRTUAL_EVIDENCE_SNAPSHOT_UNSAFE",
    "KIS_VIRTUAL_EVIDENCE_ORDER_OR_SIGNING_CALLED",
    "KIS_VIRTUAL_EVIDENCE_OMS_SUBMIT_ATTEMPTED",
    "KIS_VIRTUAL_EVIDENCE_LIVE_FLAG_ENABLED",
    "KIS_VIRTUAL_EVIDENCE_EXPORT_UNSAFE",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6I KIS virtual read-only evidence persistence and audit",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--record-smoke", action="store_true")
    group.add_argument("--status", action="store_true")
    group.add_argument("--review", action="store_true")
    group.add_argument("--export", action="store_true")

    parser.add_argument("--smoke-result-json", default=None)
    parser.add_argument("--smoke-result-id", default=None)
    parser.add_argument("--operator", default=None)
    parser.add_argument("--decision", default=None, choices=["APPROVED", "REJECTED"])
    parser.add_argument("--reason", default=None)
    parser.add_argument("--format", default="json", choices=["json", "md"])
    parser.add_argument("--source", default="cli")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON")
    return parser


def _emit(args: argparse.Namespace, payload: dict[str, Any], text: str | None = None) -> None:
    if args.json or text is None:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        print(text)


def _classify_error(exc: Exception) -> int:
    message = str(exc)
    if isinstance(exc, KisVirtualEvidenceContractError):
        reason = message.split(":", 1)[0] if message else ""
        return 4 if reason in _UNSAFE_REASONS else 1
    if isinstance(exc, KisVirtualEvidenceExportError):
        return 4
    if isinstance(exc, KisVirtualOperatorReviewError):
        return 3
    if isinstance(exc, KisVirtualEvidenceRepositoryError):
        if "FINGERPRINT_CONFLICT" in message:
            return 1
        return 3
    if "forbidden" in message.lower():
        return 4
    return 3


def _load_record_input(path: str) -> tuple[KisVirtualReadonlySmokeResult, PortfolioStateSnapshot | None]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    smoke_payload = doc.get("kis_virtual_readonly_smoke", doc)
    snapshot_payload = doc.get("portfolio_state_snapshot")
    smoke = KisVirtualReadonlySmokeResult.model_validate(smoke_payload)
    snapshot = (
        PortfolioStateSnapshot.model_validate(snapshot_payload)
        if snapshot_payload
        else None
    )
    return smoke, snapshot


async def _cmd_record(args: argparse.Namespace) -> int:
    if not args.smoke_result_json:
        _emit(args, {"status": "ERROR", "reason": "MISSING_SMOKE_RESULT_JSON"})
        return 3
    try:
        smoke, snapshot = _load_record_input(args.smoke_result_json)
    except Exception as exc:
        code = _classify_error(exc)
        _emit(args, {"status": "ERROR", "reason": str(exc)[:300]})
        return code

    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repo = KisVirtualEvidenceRepository(session)
            receipt = await repo.record_smoke_run(
                smoke,
                portfolio_snapshot=snapshot,
                source=args.source,
                now=now,
            )
            await session.commit()
    except Exception as exc:
        return _fail(args, exc)

    _emit(
        args,
        {
            "status": "OK",
            "smoke_result_id": receipt.smoke_result_id,
            "stored": receipt.stored,
            "idempotent": receipt.idempotent,
            "evidence_id": receipt.evidence_id,
        },
    )
    return 0


async def _cmd_status(args: argparse.Namespace) -> int:
    if not args.smoke_result_id:
        _emit(args, {"status": "ERROR", "reason": "MISSING_SMOKE_RESULT_ID"})
        return 3
    try:
        async with get_db_session() as session:
            repo = KisVirtualEvidenceRepository(session)
            stored = await repo.get_smoke_run(args.smoke_result_id)
    except Exception as exc:
        return _fail(args, exc)
    if stored is None:
        _emit(args, {"status": "ERROR", "reason": "SMOKE_RESULT_NOT_FOUND"})
        return 3
    summary = summarize_operator_reviews(stored)
    outcome = KisVirtualReadinessOutcome(summary["readiness_outcome"])
    _emit(
        args,
        {
            "status": "OK",
            "smoke_result_id": stored.smoke_result_id,
            "smoke_status": stored.status,
            "mode": stored.mode,
            "readiness_outcome": outcome.value,
            "network_calls": stored.network_calls,
            "position_count": stored.position_count,
            "pending_order_count": stored.pending_order_count,
            **summary,
        },
    )
    return _READINESS_EXIT[outcome]


async def _cmd_review(args: argparse.Namespace) -> int:
    if not args.smoke_result_id:
        _emit(args, {"status": "ERROR", "reason": "MISSING_SMOKE_RESULT_ID"})
        return 3
    if not args.decision:
        _emit(args, {"status": "ERROR", "reason": "MISSING_DECISION"})
        return 3
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repo = KisVirtualEvidenceRepository(session)
            review = await submit_operator_review(
                repo,
                smoke_result_id=args.smoke_result_id,
                operator_name=args.operator or "",
                decision=args.decision,
                reason=args.reason or "",
                now=now,
            )
            await session.commit()
    except Exception as exc:
        return _fail(args, exc)
    _emit(
        args,
        {
            "status": "OK",
            "review_id": review.review_id,
            "decision": review.decision.value,
            "smoke_result_id": review.smoke_result_id,
        },
    )
    return 0 if review.decision.value == "APPROVED" else 1


async def _cmd_export(args: argparse.Namespace) -> int:
    if not args.smoke_result_id:
        _emit(args, {"status": "ERROR", "reason": "MISSING_SMOKE_RESULT_ID"})
        return 3
    try:
        async with get_db_session() as session:
            repo = KisVirtualEvidenceRepository(session)
            stored = await repo.get_smoke_run(args.smoke_result_id)
        if stored is None:
            _emit(args, {"status": "ERROR", "reason": "SMOKE_RESULT_NOT_FOUND"})
            return 3
        if args.format == "md":
            text = render_evidence_markdown(stored)
            print(text)
            return 0
        bundle = export_evidence_json(stored)
    except Exception as exc:
        return _fail(args, exc)
    print(json.dumps(bundle, ensure_ascii=False))
    return 0


def _fail(args: argparse.Namespace, exc: Exception) -> int:
    code = _classify_error(exc)
    _emit(args, {"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
    return code


async def run_cli(args: argparse.Namespace) -> int:
    if args.record_smoke:
        return await _cmd_record(args)
    if args.status:
        return await _cmd_status(args)
    if args.review:
        return await _cmd_review(args)
    if args.export:
        return await _cmd_export(args)
    _emit(args, {"status": "ERROR", "reason": "NO_COMMAND"})
    return 3


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
