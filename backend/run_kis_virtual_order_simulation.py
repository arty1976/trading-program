"""P7B CLI: simulate a BLOCKED virtual order boundary decision (no submit).

Reads a P7A ``VirtualOrderBoundaryDecision`` (which must be BLOCKED with
ORDER_SUBMISSION_DISABLED) and produces P6A simulated fills plus
ledger-compatible evidence.  No order/hashkey/signing/cash-order/OMS endpoint is
ever contacted and nothing is submitted.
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

from backend.portfolio.kis_virtual_order_models import VirtualOrderBoundaryDecision
from backend.portfolio.kis_virtual_order_simulation_bridge import (
    VirtualOrderSimulationError,
    simulate_virtual_order,
)
from backend.portfolio.kis_virtual_order_simulation_contracts import (
    VirtualOrderSimulationContractError,
    export_simulation_json,
    render_simulation_markdown,
)
from backend.portfolio.kis_virtual_order_simulation_manifest import (
    VirtualOrderSimulationManifestError,
    write_simulation_manifest,
)
from backend.portfolio.kis_virtual_order_simulation_models import SimulationFillMode


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7B KIS virtual order simulation ledger bridge (no submit)",
    )
    parser.add_argument("--boundary-decision-json", required=True)
    parser.add_argument("--paper-session-id", required=True)
    parser.add_argument(
        "--fill-mode",
        default="full",
        choices=["full", "partial", "cancel", "expire"],
    )
    parser.add_argument("--output-json", default=None)
    parser.add_argument("--output-md", default=None)
    parser.add_argument(
        "--manifest-path",
        default="kis_virtual_order_simulation_evidence/kis_virtual_order_simulation_manifest.jsonl",
    )
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


async def run_cli(args: argparse.Namespace) -> int:
    try:
        decision = VirtualOrderBoundaryDecision.model_validate(
            json.loads(Path(args.boundary_decision_json).read_text(encoding="utf-8"))
        )
        fill_mode = SimulationFillMode(args.fill_mode.upper())
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    now = datetime.now(KST)
    try:
        result = simulate_virtual_order(
            decision,
            paper_session_id=args.paper_session_id,
            fill_mode=fill_mode,
            now=now,
        )
    except VirtualOrderSimulationError as exc:
        _emit({"status": "REJECTED", "error": "SimulationError", "reason": str(exc)[:300]})
        return 1

    try:
        write_simulation_manifest(Path(args.manifest_path), result)
        if args.output_json:
            path = Path(args.output_json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(export_simulation_json(result), ensure_ascii=False),
                encoding="utf-8",
                newline="\n",
            )
        if args.output_md:
            path = Path(args.output_md)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(render_simulation_markdown(result), encoding="utf-8", newline="\n")
    except (VirtualOrderSimulationContractError, VirtualOrderSimulationManifestError) as exc:
        _emit({"status": "ERROR", "error": "UnsafeEvidence", "reason": str(exc)[:300]})
        return 4
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    _emit(
        {
            "status": "COMPLETED",
            "simulation_id": result.simulation_id,
            "boundary_decision_id": result.boundary_decision_id,
            "simulated_order_id": result.simulated_order_id,
            "order_status": result.order_status.value,
            "fill_mode": result.fill_mode.value,
            "requested_quantity": result.requested_quantity,
            "filled_quantity": result.filled_quantity,
            "remaining_quantity": result.remaining_quantity,
            "cash_impact_krw": str(result.ledger.cash_impact_krw),
            "position_delta_quantity": result.ledger.position_delta_quantity,
            "submitted": result.submitted,
            "order_endpoint_called": result.order_endpoint_called,
            "signing_endpoint_called": result.signing_endpoint_called,
            "cash_order_endpoint_called": result.cash_order_endpoint_called,
            "oms_submit_attempted": result.oms_submit_attempted,
            "live_auto_enabled": result.live_auto_enabled,
            "kis_real_order_enabled": result.kis_real_order_enabled,
        }
    )
    return 0


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
