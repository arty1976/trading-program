"""P6K CLI: run the KIS virtual read-only smoke exactly once, under guards.

Real KIS virtual read endpoints are contacted only when env preflight passes
(TRADING_MODE=kis_virtual, KIS_ENV=virtual, live flags false, credentials
present), the referenced P6I evidence is operator-APPROVED, the operator passed
``--confirm-kis-virtual-readonly-smoke``, and the one-time guard allows it.
Order/hashkey/signing/cash-order/OMS are never invoked.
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

from backend.config import get_settings
from backend.db import get_db_session
from backend.portfolio.kis_virtual_evidence_contracts import (
    evaluate_kis_virtual_readiness,
)
from backend.portfolio.kis_virtual_evidence_models import KisVirtualReadinessOutcome
from backend.portfolio.kis_virtual_evidence_repository import (
    KisVirtualEvidenceRepository,
)
from backend.portfolio.kis_virtual_actual_smoke_runner import (
    build_recordable_smoke_result,
)
from backend.portfolio.kis_virtual_execution_export import (
    KisVirtualExecutionExportError,
    export_execution_json,
    render_execution_markdown,
)
from backend.portfolio.kis_virtual_execution_manifest import (
    KisVirtualExecutionManifestError,
    has_successful_execution,
    write_execution_manifest,
)
from backend.portfolio.kis_virtual_execution_models import (
    INVALID_INPUT_REASONS,
    ExecutionReason,
    ExecutionStatus,
)
from backend.portfolio.kis_virtual_execution_runner import (
    KisVirtualExecutionRunnerError,
    run_one_time_readonly_execution,
)


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6K one-time KIS virtual read-only execution guard",
    )
    parser.add_argument("--smoke-result-id", required=True)
    parser.add_argument("--operator", required=True)
    parser.add_argument("--reason", default="")
    parser.add_argument("--manifest-dir", default="kis_virtual_execution_evidence")
    parser.add_argument("--export-json", default=None)
    parser.add_argument("--export-md", default=None)
    parser.add_argument("--record-to-db", action="store_true")
    parser.add_argument("--allow-repeat-readonly-smoke", action="store_true")
    parser.add_argument("--confirm-kis-virtual-readonly-smoke", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _build_real_source():
    """Construct a read-only KIS virtual source. Patched out in tests."""
    from backend.run_kis_virtual_readonly_smoke import _build_real_source as build

    return build()


def _exit_code(status: str, outcome: str) -> int:
    if status == ExecutionStatus.PASS.value:
        return 0
    if status == ExecutionStatus.FAILED.value:
        return 1
    # BLOCKED
    if outcome in {r.value for r in INVALID_INPUT_REASONS}:
        return 3
    return 2


async def run_cli(args: argparse.Namespace) -> int:
    now = datetime.now(KST)
    manifest_path = Path(args.manifest_dir) / "kis_virtual_execution_manifest.jsonl"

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
    try:
        existing_pass = has_successful_execution(manifest_path, stored.smoke_result_id)
    except KisVirtualExecutionManifestError as exc:
        _emit({"status": "ERROR", "error": "ManifestError", "reason": str(exc)[:300]})
        return 3

    settings = get_settings()

    record_pass = None
    if args.record_to_db:
        async def record_pass(p6j_result):  # noqa: ANN001
            recordable = build_recordable_smoke_result(p6j_result, now=now)
            async with get_db_session() as session:
                repo = KisVirtualEvidenceRepository(session)
                await repo.record_smoke_run(recordable, source="p6k_actual", now=now)
                await session.commit()
            return recordable.result_id

    try:
        result = await run_one_time_readonly_execution(
            settings=settings,
            build_source=lambda: _build_real_source(),
            approved=approved,
            confirmed=args.confirm_kis_virtual_readonly_smoke,
            allow_repeat=args.allow_repeat_readonly_smoke,
            reason=args.reason,
            existing_pass_exists=existing_pass,
            smoke_result_id=stored.smoke_result_id,
            readiness_pack_id=stored.readiness_pack_id,
            readiness_decision_id=stored.readiness_decision_id,
            operator_name=args.operator,
            now=now,
            record_pass=record_pass,
        )
        write_execution_manifest(manifest_path, result)
        if args.export_json:
            path = Path(args.export_json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(export_execution_json(result), ensure_ascii=False),
                encoding="utf-8",
                newline="\n",
            )
        if args.export_md:
            path = Path(args.export_md)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_execution_markdown(result), encoding="utf-8", newline="\n")
    except (KisVirtualExecutionExportError, KisVirtualExecutionManifestError) as exc:
        _emit({"status": "ERROR", "error": "UnsafeEvidence", "reason": str(exc)[:300]})
        return 4
    except KisVirtualExecutionRunnerError as exc:
        _emit({"status": "ERROR", "error": "RunnerError", "reason": str(exc)[:300]})
        return 3
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    _emit(
        {
            "status": result.status.value,
            "outcome_reason": result.outcome_reason.value,
            "execution_id": result.execution_id,
            "smoke_result_id": result.smoke_result_id,
            "contacted_kis": result.contacted_kis,
            "credentials_present": result.credentials_present,
            "credential_count": result.credential_count,
            "p6j_attempt_id": result.p6j_attempt_id,
            "p6i_record_id": result.p6i_record_id,
            "position_count": result.position_count,
            "open_order_count": result.open_order_count,
            "network_calls": result.network_calls,
            "order_endpoint_called": result.order_endpoint_called,
            "signing_endpoint_called": result.signing_endpoint_called,
            "cash_order_endpoint_called": result.cash_order_endpoint_called,
            "oms_submit_attempted": result.oms_submit_attempted,
            "live_auto_enabled": result.live_auto_enabled,
            "kis_real_order_enabled": result.kis_real_order_enabled,
        }
    )
    return _exit_code(result.status.value, result.outcome_reason.value)


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
