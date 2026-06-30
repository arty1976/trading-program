"""P7A CLI: evaluate a virtual order intent at the fail-closed boundary.

The boundary validates the intent against a P5G portfolio state and always
blocks submission (KIS_REAL_ORDER_ENABLED=false).  No order/hashkey/cash-order/
OMS endpoint is ever contacted; only safe boundary evidence is emitted.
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

from backend.portfolio.models import PortfolioStateSnapshot
from backend.portfolio.kis_virtual_order_boundary import (
    VirtualOrderBoundaryError,
    evaluate_virtual_order_boundary,
)
from backend.portfolio.kis_virtual_order_contracts import (
    VirtualOrderContractError,
    export_virtual_order_json,
    render_virtual_order_markdown,
)
from backend.portfolio.kis_virtual_order_manifest import (
    VirtualOrderManifestError,
    write_virtual_order_manifest,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryStatus,
    VirtualOrderIntent,
)


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7A KIS virtual order boundary (no-submit, fail-closed)",
    )
    parser.add_argument("--intent-json", required=True)
    parser.add_argument("--portfolio-snapshot", required=True)
    parser.add_argument("--manifest-dir", default="kis_virtual_order_evidence")
    parser.add_argument("--export-json", default=None)
    parser.add_argument("--export-md", default=None)
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _exit_code(status: str) -> int:
    if status == VirtualOrderBoundaryStatus.BLOCKED.value:
        return 0
    return 1


async def run_cli(args: argparse.Namespace) -> int:
    try:
        intent = VirtualOrderIntent.model_validate(
            json.loads(Path(args.intent_json).read_text(encoding="utf-8"))
        )
        snapshot = PortfolioStateSnapshot.model_validate(
            json.loads(Path(args.portfolio_snapshot).read_text(encoding="utf-8"))
        )
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    now = datetime.now(KST)
    try:
        decision = evaluate_virtual_order_boundary(intent, snapshot, now=now)
        write_virtual_order_manifest(
            Path(args.manifest_dir) / "kis_virtual_order_manifest.jsonl",
            decision,
        )
        if args.export_json:
            path = Path(args.export_json)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(export_virtual_order_json(decision), ensure_ascii=False),
                encoding="utf-8",
                newline="\n",
            )
        if args.export_md:
            path = Path(args.export_md)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                render_virtual_order_markdown(decision), encoding="utf-8", newline="\n"
            )
    except (VirtualOrderContractError, VirtualOrderManifestError) as exc:
        _emit({"status": "ERROR", "error": "UnsafeEvidence", "reason": str(exc)[:300]})
        return 4
    except VirtualOrderBoundaryError as exc:
        _emit({"status": "ERROR", "error": "BoundaryError", "reason": str(exc)[:300]})
        return 3
    except Exception as exc:  # pragma: no cover - defensive fail-closed
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return 3

    _emit(
        {
            "status": decision.status.value,
            "decision_id": decision.decision_id,
            "client_intent_ref": decision.client_intent_ref,
            "symbol": decision.symbol,
            "side": decision.side.value,
            "reason_codes": decision.reason_codes,
            "submitted": decision.submitted,
            "order_endpoint_called": decision.order_endpoint_called,
            "signing_endpoint_called": decision.signing_endpoint_called,
            "cash_order_endpoint_called": decision.cash_order_endpoint_called,
            "oms_submit_attempted": decision.oms_submit_attempted,
            "live_auto_enabled": decision.live_auto_enabled,
            "kis_real_order_enabled": decision.kis_real_order_enabled,
        }
    )
    return _exit_code(decision.status.value)


def main() -> None:
    args = build_parser().parse_args()
    raise SystemExit(asyncio.run(run_cli(args)))


if __name__ == "__main__":
    main()
