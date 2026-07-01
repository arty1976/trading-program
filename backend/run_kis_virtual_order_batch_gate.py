"""P7D CLI for a no-submit multi-intent portfolio impact gate."""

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

from backend.portfolio.kis_virtual_order_batch_builder import VirtualOrderBatchBuilder
from backend.portfolio.kis_virtual_order_batch_contracts import (
    export_virtual_order_batch_json,
    render_virtual_order_batch_markdown,
)
from backend.portfolio.kis_virtual_order_batch_manifest import (
    write_virtual_order_batch_manifest,
)
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatchPolicy,
    VirtualOrderBatchStatus,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderIntent,
    assert_virtual_order_safe,
)
from backend.portfolio.models import PortfolioStateSnapshot


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7D no-submit virtual-order batch portfolio impact gate"
    )
    parser.add_argument("--intents-json", required=True)
    parser.add_argument("--portfolio-state-json", required=True)
    parser.add_argument("--policy-json")
    parser.add_argument("--manifest-path", required=True)
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load_json(path: str) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _load_inputs(args: argparse.Namespace):
    intents_doc = _load_json(args.intents_json)
    portfolio_doc = _load_json(args.portfolio_state_json)
    policy_doc = _load_json(args.policy_json) if args.policy_json else {}
    assert_virtual_order_safe(intents_doc)
    assert_virtual_order_safe(portfolio_doc)
    assert_virtual_order_safe(policy_doc)
    raw_intents = (
        intents_doc.get("virtual_order_intents", intents_doc)
        if isinstance(intents_doc, dict)
        else intents_doc
    )
    raw_portfolio = (
        portfolio_doc.get("portfolio_state_snapshot", portfolio_doc)
        if isinstance(portfolio_doc, dict)
        else portfolio_doc
    )
    if not isinstance(raw_intents, list):
        raise ValueError("INTENTS_JSON_MUST_BE_A_LIST")
    return (
        [VirtualOrderIntent.model_validate(item) for item in raw_intents],
        PortfolioStateSnapshot.model_validate(raw_portfolio),
        VirtualOrderBatchPolicy.model_validate(policy_doc),
    )


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in (
            "forbidden",
            "secret",
            "token",
            "account_no",
            "hashkey",
            "tr_id",
            "broker_order_id",
            "raw payload",
        )
    ):
        return 4
    return 3


async def run_cli(args: argparse.Namespace) -> int:
    try:
        intents, portfolio, policy = _load_inputs(args)
        batch = VirtualOrderBatchBuilder().build_from_intents(
            intents,
            portfolio,
            policy=policy,
            now=datetime.now(KST),
        )
        write_virtual_order_batch_manifest(args.manifest_path, batch)
        bundle = export_virtual_order_batch_json(batch)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(bundle, ensure_ascii=True, indent=2) + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            target = Path(args.output_md)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                render_virtual_order_batch_markdown(batch), encoding="utf-8"
            )
        _emit(
            {
                "status": batch.status.value,
                "readiness": batch.readiness.value,
                "batch_id": batch.batch_id,
                "reason_codes": batch.reason_codes,
                "intent_count": len(batch.items),
                "batch_notional_krw": str(batch.impact.batch_notional_krw),
                "operator_review_state": batch.operator_review_state.value,
                "downstream_ready": batch.downstream_ready,
                "submitted": False,
                "order_endpoint_called": False,
                "signing_endpoint_called": False,
                "cash_order_endpoint_called": False,
                "oms_submit_attempted": False,
                "live_auto_enabled": False,
                "kis_real_order_enabled": False,
            }
        )
        return 0 if batch.status is VirtualOrderBatchStatus.BLOCKED else 1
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
