"""P7I fixture/file-only multi-run readiness CLI; never submits orders."""

from __future__ import annotations

import argparse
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

from backend.portfolio.kis_virtual_multirun_readiness_builder import (
    build_multirun_readiness,
)
from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    export_multirun_readiness_json,
    render_multirun_readiness_markdown,
)
from backend.portfolio.kis_virtual_multirun_readiness_manifest import (
    write_multirun_readiness_manifest,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    MultirunReadinessPolicy,
    MultirunReadinessStatus,
    PaperRunReadinessInput,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KST = ZoneInfo("Asia/Seoul")


class VirtualMultirunCliUnsafeError(RuntimeError):
    """Raised when CLI input contains secret/raw or enabled execution flags."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P7I multi-run paper promotion readiness gate (no submit)"
    )
    parser.add_argument("--promotion-json", action="append", required=True)
    parser.add_argument("--min-ready-runs", type=int)
    parser.add_argument("--policy-json")
    parser.add_argument(
        "--manifest-path",
        default=(
            "kis_virtual_multirun_readiness_evidence/"
            "kis_virtual_multirun_readiness_manifest.jsonl"
        ),
    )
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_input(path: str) -> PaperRunReadinessInput:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    try:
        assert_virtual_order_safe(document)
    except Exception as exc:
        raise VirtualMultirunCliUnsafeError("P7I_CLI_UNSAFE_INPUT") from exc
    _assert_false_execution_flags(document)
    if "promotion_input" in document:
        payload = document["promotion_input"]
    elif "multirun_input" in document:
        payload = document["multirun_input"]
    elif "promotion_evidence" in document and "run_metrics" in document:
        payload = {
            "promotion": document["promotion_evidence"],
            **document["run_metrics"],
        }
    else:
        payload = document
    return PaperRunReadinessInput.model_validate(payload)


def _load_policy(
    path: str | None, min_ready_runs: int | None
) -> MultirunReadinessPolicy:
    payload: dict[str, Any] = {}
    if path:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        try:
            assert_virtual_order_safe(payload)
        except Exception as exc:
            raise VirtualMultirunCliUnsafeError("P7I_CLI_UNSAFE_POLICY") from exc
    if min_ready_runs is not None:
        payload["min_ready_runs"] = min_ready_runs
    return MultirunReadinessPolicy.model_validate(payload)


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "secret")):
        return 4
    return 3


def _assert_false_execution_flags(value: Any) -> None:
    false_only = {
        "submitted",
        "order_endpoint_called",
        "signing_endpoint_called",
        "cash_order_endpoint_called",
        "oms_submit_attempted",
        "live_auto_enabled",
        "kis_real_order_enabled",
        "virtual_execution_allowed",
    }
    if isinstance(value, dict):
        for key, item in value.items():
            if key in false_only and item is not False:
                raise VirtualMultirunCliUnsafeError(
                    f"P7I_CLI_UNSAFE_EXECUTION_FLAG:{key}"
                )
            _assert_false_execution_flags(item)
    elif isinstance(value, list):
        for item in value:
            _assert_false_execution_flags(item)


def run_cli(args: argparse.Namespace) -> int:
    try:
        inputs = [_load_input(path) for path in args.promotion_json]
        policy = _load_policy(args.policy_json, args.min_ready_runs)
        evidence = build_multirun_readiness(
            inputs,
            policy=policy,
            now=datetime.now(KST),
        )
        write_multirun_readiness_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_multirun_readiness_json(evidence),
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
                render_multirun_readiness_markdown(evidence),
                encoding="utf-8",
            )
        _emit(
            {
                "status": evidence.status.value,
                "readiness_id": evidence.readiness_id,
                "run_count": evidence.metrics.run_count,
                "session_count": evidence.metrics.session_count,
                "strategy_count": evidence.metrics.strategy_count,
                "batch_count": evidence.metrics.batch_count,
                "reason_codes": evidence.reason_codes,
                "virtual_execution_allowed": False,
                "network_calls": 0,
                "submitted": False,
                "order_endpoint_called": False,
                "signing_endpoint_called": False,
                "cash_order_endpoint_called": False,
                "oms_submit_attempted": False,
                "live_auto_enabled": False,
                "kis_real_order_enabled": False,
            }
        )
        return (
            0
            if evidence.status
            is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY
            else 1
        )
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
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
