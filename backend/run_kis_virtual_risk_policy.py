"""P8C CLI for no-submit versioned risk policy evidence."""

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

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_risk_policy_builder import (
    build_versioned_risk_policy,
)
from backend.portfolio.kis_virtual_risk_policy_contracts import (
    VirtualRiskPolicyContractError,
    export_risk_policy_json,
    render_risk_policy_markdown,
    risk_policy_design_source_from_export,
)
from backend.portfolio.kis_virtual_risk_policy_manifest import (
    write_risk_policy_manifest,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    RiskPolicyStatus,
    VersionedRiskPolicyContract,
)


KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8C versioned pre-trade risk policy contract (no submit)"
    )
    parser.add_argument("--design-json", required=True)
    parser.add_argument("--risk-policy-json", required=True)
    parser.add_argument(
        "--manifest-path",
        default="kis_virtual_risk_policies/kis_virtual_risk_policy_manifest.jsonl",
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
        raise ValueError("P8C_JSON_OBJECT_REQUIRED")
    assert_operator_package_payload_safe(value)
    return value


def _extract_policy(document: dict[str, Any]) -> dict[str, Any]:
    nested = document.get("risk_policy") or document.get("policy")
    return nested if isinstance(nested, dict) else document


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if isinstance(exc, VirtualRiskPolicyContractError) and any(
        marker in message for marker in ("unsafe", "payload")
    ):
        return 4
    if any(
        marker in message
        for marker in ("unsafe", "secret", "forbidden", "raw_payload")
    ):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        source = risk_policy_design_source_from_export(
            _load_document(args.design_json)
        )
        policy = VersionedRiskPolicyContract.model_validate(
            _extract_policy(_load_document(args.risk_policy_json))
        )
        evidence = build_versioned_risk_policy(
            source,
            policy,
            now=datetime.now(KST),
        )
        write_risk_policy_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_risk_policy_json(evidence),
                    ensure_ascii=False,
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            target = Path(args.output_md)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_risk_policy_markdown(evidence), encoding="utf-8")
        _emit(
            {
                "status": evidence.status.value,
                "risk_policy_id": evidence.risk_policy_id,
                "policy_version": evidence.policy.policy_version,
                "design_id": evidence.design_id,
                "design_status": evidence.design_status.value,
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
        return 0 if evidence.status is RiskPolicyStatus.RISK_POLICY_READY else 1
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
