"""P6J CLI: one approval-gated ACTUAL KIS virtual read-only smoke.

The real KIS virtual read endpoints are contacted ONLY when the operator passes
``--confirm-kis-virtual-readonly-smoke`` AND the referenced P6I evidence is
operator-APPROVED (readiness READY).  Order, hashkey/signing, cash-order, and
OMS submit are never invoked.  All output and stored evidence is
secret-safe / order-field-safe.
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
from backend.portfolio.kis_virtual_evidence_contracts import (
    evaluate_kis_virtual_readiness,
)
from backend.portfolio.kis_virtual_evidence_models import KisVirtualReadinessOutcome
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_actual_smoke_contracts import (
    KisVirtualActualSmokeContractError,
    export_actual_smoke_json,
    render_actual_smoke_markdown,
)
from backend.portfolio.kis_virtual_actual_smoke_manifest import (
    write_actual_smoke_manifest,
)
from backend.portfolio.kis_virtual_actual_smoke_models import (
    ActualSmokeFailureReason,
    ActualSmokeStatus,
)
from backend.portfolio.kis_virtual_actual_smoke_runner import (
    KisVirtualActualSmokeError,
    build_recordable_smoke_result,
    run_actual_kis_virtual_readonly_smoke,
)


KST = ZoneInfo("Asia/Seoul")

_GATE_REASONS = {
    ActualSmokeFailureReason.NOT_CONFIRMED.value,
    ActualSmokeFailureReason.APPROVAL_NOT_GRANTED.value,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6J approval-gated actual KIS virtual read-only smoke",
    )
    parser.add_argument("--smoke-result-id", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--manifest-dir", default="kis_virtual_actual_smoke_evidence")
    parser.add_argument("--markdown-out", default=None)
    parser.add_argument("--record-to-db", action="store_true")
    parser.add_argument(
        "--confirm-kis-virtual-readonly-smoke",
        action="store_true",
        help="Explicitly authorize a single REAL KIS virtual read-only contact",
    )
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _build_real_source():
    """Construct a read-only KIS virtual source. Patched out in tests."""
    from backend.run_kis_virtual_readonly_smoke import _build_real_source as build

    return build()


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    try:
        async with get_db_session() as session:
            repo = KisVirtualEvidenceRepository(session)
            stored = await repo.get_smoke_run(args.smoke_result_id)
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3
    if stored is None:
        _emit({"status": "ERROR", "reason": "SMOKE_RESULT_NOT_FOUND"})
        return 3

    approved = evaluate_kis_virtual_readiness(stored) is KisVirtualReadinessOutcome.READY
    confirmed = args.confirm_kis_virtual_readonly_smoke

    query_source = None
    if confirmed and approved:
        try:
            query_source = _build_real_source()
        except Exception as exc:
            _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
            return 3

    try:
        result = await run_actual_kis_virtual_readonly_smoke(
            query_source=query_source,
            approved=approved,
            confirmed=confirmed,
            approved_smoke_result_id=stored.smoke_result_id,
            readiness_pack_id=stored.readiness_pack_id,
            readiness_decision_id=stored.readiness_decision_id,
            operator_name=args.operator,
            now=now,
        )
        write_actual_smoke_manifest(
            Path(args.manifest_dir) / "kis_virtual_actual_smoke_manifest.jsonl",
            result,
        )
        if args.markdown_out:
            markdown_path = Path(args.markdown_out)
            markdown_path.parent.mkdir(parents=True, exist_ok=True)
            markdown_path.write_text(
                render_actual_smoke_markdown(result), encoding="utf-8", newline="\n"
            )
    except KisVirtualActualSmokeContractError as exc:
        _emit({"status": "ERROR", "error": "ContractError", "reason": str(exc)[:300]})
        return 4
    except KisVirtualActualSmokeError as exc:
        _emit({"status": "ERROR", "error": "RunnerError", "reason": str(exc)[:300]})
        return 3
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    recorded_smoke_result_id = None
    if result.status is ActualSmokeStatus.PASS and args.record_to_db:
        try:
            recordable = build_recordable_smoke_result(result, now=now)
            async with get_db_session() as session:
                repo = KisVirtualEvidenceRepository(session)
                await repo.record_smoke_run(recordable, source="p6j_actual", now=now)
                await session.commit()
            recorded_smoke_result_id = recordable.result_id
        except Exception as exc:
            _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
            return 3

    _emit(
        {
            "status": result.status.value,
            "attempt_id": result.attempt_id,
            "approved_smoke_result_id": result.approved_smoke_result_id,
            "confirmed": result.confirmed,
            "contacted_kis": result.contacted_kis,
            "failure_reason": result.failure_reason.value if result.failure_reason else None,
            "position_count": result.position_count,
            "open_order_count": result.open_order_count,
            "network_calls": result.network_calls,
            "order_endpoint_called": result.order_endpoint_called,
            "signing_endpoint_called": result.signing_endpoint_called,
            "cash_order_endpoint_called": result.cash_order_endpoint_called,
            "oms_submit_attempted": result.oms_submit_attempted,
            "live_auto_enabled": result.live_auto_enabled,
            "kis_real_order_enabled": result.kis_real_order_enabled,
            "recorded_smoke_result_id": recorded_smoke_result_id,
        }
    )
    return _exit_code(result.status.value, result.failure_reason.value if result.failure_reason else None)


def _exit_code(status: str, failure_reason: str | None) -> int:
    if status == ActualSmokeStatus.PASS.value:
        return 0
    if failure_reason in _GATE_REASONS:
        return 2
    return 1


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
