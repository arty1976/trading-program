"""P6H KIS virtual read-only smoke CLI.

Loads a P6G readiness decision, then runs the read-only smoke check.  The
default path is fixture-only with zero network calls.  Real KIS virtual reads
happen ONLY when ``--confirm-kis-virtual-readonly-smoke`` is passed; even then
only balance/open-order read endpoints are touched and only safe
counts/status/fingerprint are emitted.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.paper_trading.promotion_evidence_models import VirtualReadinessDecision
from backend.portfolio.kis_virtual_readonly_contracts import (
    export_smoke_evidence_json,
    render_smoke_markdown,
)
from backend.portfolio.kis_virtual_readonly_manifest import write_smoke_manifest
from backend.portfolio.kis_virtual_readonly_smoke import (
    KisVirtualReadonlySmokeError,
    run_kis_virtual_readonly_smoke,
)
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlyStatus


KST = ZoneInfo("Asia/Seoul")

_EXIT_BY_STATUS = {
    KisVirtualReadonlyStatus.PASS: 0,
    KisVirtualReadonlyStatus.FAIL: 1,
    KisVirtualReadonlyStatus.BLOCKED: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P6H KIS virtual read-only smoke / portfolio state adapter",
    )
    parser.add_argument(
        "--readiness-manifest",
        required=True,
        help="Path to the P6G promotion_evidence_manifest.jsonl input",
    )
    parser.add_argument(
        "--readiness-decision-id",
        default=None,
        help="Optional PVR- decision id; defaults to the latest READY decision",
    )
    parser.add_argument(
        "--fixture",
        default=None,
        help="Path to a KIS virtual readout fixture JSON (FIXTURE mode)",
    )
    parser.add_argument(
        "--as-of-date",
        default=None,
        help="Session date YYYY-MM-DD; defaults to today (KST)",
    )
    parser.add_argument(
        "--manifest-dir",
        default="kis_virtual_readonly_evidence",
    )
    parser.add_argument(
        "--markdown-out",
        default=None,
        help="Optional path to write the operator-review Markdown summary",
    )
    parser.add_argument(
        "--confirm-kis-virtual-readonly-smoke",
        action="store_true",
        help="Explicitly authorize a REAL KIS virtual read-only smoke check",
    )
    return parser


def load_readiness(
    manifest_path: Path,
    decision_id: str | None,
) -> VirtualReadinessDecision:
    if not manifest_path.exists():
        raise FileNotFoundError("READINESS_MANIFEST_NOT_FOUND")
    selected: VirtualReadinessDecision | None = None
    for line in manifest_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        payload = record.get("virtual_readiness_decision")
        if not payload:
            continue
        if decision_id is not None and payload.get("decision_id") != decision_id:
            continue
        decision = VirtualReadinessDecision.model_validate(payload)
        if decision_id is not None:
            return decision
        if decision.status.value == "READY":
            selected = decision
    if selected is None:
        raise ValueError("NO_READY_READINESS_DECISION_FOUND")
    return selected


def _load_fixture(path: str | None) -> dict[str, Any] | None:
    if not path:
        return None
    return json.loads(Path(path).read_text(encoding="utf-8"))


async def run_cli(args: argparse.Namespace) -> int:
    try:
        readiness = load_readiness(
            Path(args.readiness_manifest),
            args.readiness_decision_id,
        )
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "reason": str(exc)[:300]}, ensure_ascii=False))
        return 3

    as_of_date = (
        date.fromisoformat(args.as_of_date)
        if args.as_of_date
        else datetime.now(KST).date()
    )
    now = datetime.now(KST)

    query_source = None
    if args.confirm_kis_virtual_readonly_smoke:
        try:
            query_source = _build_real_source()
        except Exception as exc:
            print(
                json.dumps(
                    {"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]},
                    ensure_ascii=False,
                )
            )
            return 3

    try:
        result = await run_kis_virtual_readonly_smoke(
            readiness=readiness,
            now=now,
            as_of_date=as_of_date,
            fixture_readout=_load_fixture(args.fixture),
            query_source=query_source,
            confirm_real_smoke=args.confirm_kis_virtual_readonly_smoke,
        )
        write_smoke_manifest(
            Path(args.manifest_dir) / "kis_virtual_readonly_manifest.jsonl",
            result,
        )
        bundle = export_smoke_evidence_json(result)
        if args.markdown_out:
            markdown_path = Path(args.markdown_out)
            markdown_path.parent.mkdir(parents=True, exist_ok=True)
            markdown_path.write_text(
                render_smoke_markdown(result),
                encoding="utf-8",
                newline="\n",
            )
    except KisVirtualReadonlySmokeError as exc:
        print(
            json.dumps(
                {"status": "ERROR", "error": "KisVirtualReadonlySmokeError", "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 3
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        print(
            json.dumps(
                {"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]},
                ensure_ascii=False,
            )
        )
        return 1

    output = {
        "status": result.status.value,
        "mode": result.mode.value,
        "result_id": result.result_id,
        "readiness_decision_id": result.readiness_decision_id,
        "position_count": result.position_count,
        "pending_order_count": result.pending_order_count,
        "cash_present": result.cash_present,
        "portfolio_state_status": (
            result.portfolio_state_status.value
            if result.portfolio_state_status is not None
            else None
        ),
        "reason_codes": result.reason_codes,
        "network_calls": result.network_calls,
        "oms_submit_attempted": result.oms_submit_attempted,
        "order_endpoint_called": result.order_endpoint_called,
        "signing_endpoint_called": result.signing_endpoint_called,
        "live_auto_enabled": result.live_auto_enabled,
        "kis_real_order_enabled": result.kis_real_order_enabled,
        "bundle_schema_version": bundle["schema_version"],
    }
    print(json.dumps(output, ensure_ascii=False))
    return _EXIT_BY_STATUS[result.status]


def _build_real_source() -> "_KisVirtualAdapterReadonlySource":
    from backend.execution.broker_adapter import BrokerAdapterPurpose
    from backend.execution.kis_adapter import create_kis_adapter

    adapter = create_kis_adapter(purpose=BrokerAdapterPurpose.READ_ONLY_SMOKE)
    return _KisVirtualAdapterReadonlySource(adapter)


class _KisVirtualAdapterReadonlySource:
    """Read-only projection over KISVirtualAdapter; no order/hashkey calls."""

    environment = "virtual"

    def __init__(self, adapter: Any) -> None:
        self._adapter = adapter

    async def read_positions(self) -> list[dict[str, Any]]:
        rows = await self._adapter.get_positions()
        return [
            {"symbol": str(row.get("symbol")), "held_shares": int(row.get("quantity", 0))}
            for row in rows
        ]

    async def read_open_orders(self) -> list[dict[str, Any]]:
        rows = await self._adapter.get_open_orders()
        return [{"status": str(row.get("status", "SUBMITTED"))} for row in rows]


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
