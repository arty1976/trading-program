"""P8G CLI for no-submit versioned exit policy evaluation evidence."""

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

from backend.portfolio.kis_virtual_exit_policy_builder import (
    build_versioned_exit_policy,
)
from backend.portfolio.kis_virtual_exit_policy_contracts import (
    VirtualExitPolicyContractError,
    exit_parent_policy_source_from_export,
    export_exit_evaluation_json,
    render_exit_evaluation_markdown,
)
from backend.portfolio.kis_virtual_exit_policy_evaluator import evaluate_exit_policy
from backend.portfolio.kis_virtual_exit_policy_manifest import (
    write_exit_policy_manifest,
)
from backend.portfolio.kis_virtual_exit_policy_models import (
    ExitEvaluationContext,
    ExitEvaluationStatus,
    ExitPositionSnapshot,
    VersionedExitPolicyContract,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    ExitEvaluationStatus.HOLD: 0,
    ExitEvaluationStatus.EXIT_TRIGGERED: 1,
    ExitEvaluationStatus.NOT_READY: 2,
    ExitEvaluationStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8G versioned exit policy evaluator (no submit)"
    )
    parser.add_argument("--policy-json", required=True)
    parser.add_argument("--exit-policy-json", required=True)
    parser.add_argument("--positions-json", required=True)
    parser.add_argument("--context-json", required=True)
    parser.add_argument(
        "--manifest-path",
        default="kis_virtual_exit_policy/kis_virtual_exit_evaluation_manifest.jsonl",
    )
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _load_document(path: str) -> Any:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_operator_package_payload_safe(value)
    return value


def _extract_object(document: Any, *keys: str) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("P8G_JSON_OBJECT_REQUIRED")
    for key in keys:
        if isinstance(document.get(key), dict):
            return dict(document[key])
    return dict(document)


def _extract_positions(document: Any) -> list[dict[str, Any]]:
    if isinstance(document, list):
        values = document
    elif isinstance(document, dict) and isinstance(document.get("positions"), list):
        values = document["positions"]
    elif isinstance(document, dict):
        values = [document.get("position") or document]
    else:
        raise ValueError("P8G_POSITIONS_JSON_INVALID")
    return [dict(item) for item in values]


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if isinstance(exc, VirtualExitPolicyContractError) and "unsafe" in message:
        return 4
    if any(
        marker in message
        for marker in ("unsafe", "secret", "forbidden", "raw_payload", "broker")
    ):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        source = exit_parent_policy_source_from_export(
            _load_document(args.policy_json)
        )
        policy = VersionedExitPolicyContract.model_validate(
            _extract_object(_load_document(args.exit_policy_json), "exit_policy", "policy")
        )
        positions = [
            ExitPositionSnapshot.model_validate(item)
            for item in _extract_positions(_load_document(args.positions_json))
        ]
        context = ExitEvaluationContext.model_validate(
            _extract_object(_load_document(args.context_json), "context")
        )
        generated_at = datetime.now(KST)
        policy_result = build_versioned_exit_policy(
            source,
            policy,
            now=context.now or generated_at,
        )
        evidence = evaluate_exit_policy(
            source,
            policy_result,
            positions,
            context,
            now=generated_at,
        )
        write_exit_policy_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(
                    export_exit_evaluation_json(evidence),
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
                render_exit_evaluation_markdown(evidence), encoding="utf-8"
            )
        _emit(
            {
                "status": evidence.status.value,
                "exit_evaluation_id": evidence.exit_evaluation_id,
                "exit_policy_id": evidence.exit_policy.exit_policy_id,
                "parent_policy_id": evidence.parent_policy_id,
                "position_count": len(evidence.position_snapshots),
                "sell_intent_candidate_count": len(evidence.sell_intent_candidates),
                "primary_triggers": [
                    item.primary_trigger.value
                    for item in evidence.evaluations
                    if item.primary_trigger is not None
                ],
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
        return _EXIT[evidence.status]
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
