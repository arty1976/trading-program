"""P8A CLI for no-submit risk/OMS/live-gate design evidence."""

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

from backend.portfolio.kis_virtual_live_gate_design_builder import (
    build_virtual_live_gate_design,
)
from backend.portfolio.kis_virtual_live_gate_design_contracts import (
    VirtualLiveGateDesignContractError,
    export_live_gate_design_json,
    operator_package_from_export,
    render_live_gate_design_markdown,
)
from backend.portfolio.kis_virtual_live_gate_design_manifest import (
    write_live_gate_design_manifest,
)
from backend.portfolio.kis_virtual_live_gate_design_models import (
    LiveGateDesignPolicy,
    LiveGateDesignStatus,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8A risk/OMS/live-gate design contract (no submit)"
    )
    parser.add_argument("--operator-package-json", required=True)
    parser.add_argument("--risk-policy-json")
    parser.add_argument(
        "--manifest-path",
        default=(
            "kis_virtual_live_gate_designs/"
            "kis_virtual_live_gate_design_manifest.jsonl"
        ),
    )
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_document(path: str) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("P8A_JSON_OBJECT_REQUIRED")
    assert_operator_package_payload_safe(value)
    return value


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if isinstance(exc, VirtualLiveGateDesignContractError) and any(
        marker in message for marker in ("unsafe", "payload")
    ):
        return 4
    if any(marker in message for marker in ("unsafe", "secret", "forbidden")):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        package = operator_package_from_export(
            _load_document(args.operator_package_json)
        )
        policy = (
            LiveGateDesignPolicy.model_validate(_load_document(args.risk_policy_json))
            if args.risk_policy_json
            else LiveGateDesignPolicy()
        )
        evidence = build_virtual_live_gate_design(
            package,
            policy=policy,
            now=datetime.now(KST),
        )
        write_live_gate_design_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_live_gate_design_json(evidence),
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
                render_live_gate_design_markdown(evidence),
                encoding="utf-8",
            )
        _emit(
            {
                "status": evidence.status.value,
                "design_id": evidence.design_id,
                "operator_package_id": evidence.operator_package_id,
                "readiness_id": evidence.readiness_id,
                "virtual_execution_allowed": False,
                "order_submission_allowed": False,
                "hashkey_allowed": False,
                "signing_allowed": False,
                "cash_order_allowed": False,
                "oms_submit_allowed": False,
                "network_calls": 0,
                "submitted": False,
                "oms_submit_attempted": False,
            }
        )
        return 0 if evidence.status is LiveGateDesignStatus.DESIGN_READY else 1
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
