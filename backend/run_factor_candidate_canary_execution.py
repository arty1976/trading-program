"""P8R CLI for read-only multi-day candidate-scoring canary execution evidence."""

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

from backend.portfolio.factor_candidate_canary_contracts import assert_candidate_scoring_canary_payload_safe
from backend.portfolio.factor_candidate_canary_execution_contracts import canary_execution_plan_from_document
from backend.portfolio.factor_candidate_canary_execution_export import (
    export_candidate_canary_execution_json,
    render_candidate_canary_execution_markdown,
)
from backend.portfolio.factor_candidate_canary_execution_manifest import write_candidate_canary_execution_manifest
from backend.portfolio.factor_candidate_canary_execution_models import (
    CandidateCanaryExecutionStatus,
    CandidateScoringCanaryDailyInput,
    CandidateScoringCanaryExecutionConfig,
)
from backend.portfolio.factor_candidate_canary_execution_runner import run_candidate_scoring_canary_execution


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    CandidateCanaryExecutionStatus.CANARY_OBSERVED: 0,
    CandidateCanaryExecutionStatus.CANARY_BREACH_DETECTED: 1,
    CandidateCanaryExecutionStatus.EXECUTION_BLOCKED: 1,
    CandidateCanaryExecutionStatus.FAIL: 1,
    CandidateCanaryExecutionStatus.NOT_READY: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P8R read-only candidate-scoring canary execution evidence")
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--source-plan-json")
    parser.add_argument("--daily-inputs-json", required=True)
    parser.add_argument("--manifest-path")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> Any:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_candidate_scoring_canary_payload_safe(document)
    return document


def _write(path: str, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "secret", "token", "raw", "account", "hashkey", "tr_id", "broker_order_id", "submitted", "order_endpoint")):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        config_doc = _load(args.config_json)
        if not isinstance(config_doc, dict):
            raise ValueError("P8R_CONFIG_OBJECT_REQUIRED")
        config = CandidateScoringCanaryExecutionConfig.model_validate(
            config_doc.get("candidate_canary_execution_config", config_doc)
        )
        plan = canary_execution_plan_from_document(_load(args.source_plan_json)) if args.source_plan_json else None
        daily_doc = _load(args.daily_inputs_json)
        daily_payload = daily_doc.get("daily_inputs", daily_doc) if isinstance(daily_doc, dict) else daily_doc
        if not isinstance(daily_payload, list):
            raise ValueError("P8R_DAILY_INPUT_LIST_REQUIRED")
        daily_inputs = [CandidateScoringCanaryDailyInput.model_validate(item) for item in daily_payload]
        evidence = run_candidate_scoring_canary_execution(plan, daily_inputs, config, now=datetime.now(KST))
        payload = export_candidate_canary_execution_json(evidence)
        if args.manifest_path:
            write_candidate_canary_execution_manifest(args.manifest_path, evidence)
        if args.output_json:
            _write(args.output_json, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        if args.output_md:
            _write(args.output_md, render_candidate_canary_execution_markdown(evidence))
        if args.json or not (args.output_json or args.output_md):
            print(json.dumps(payload, ensure_ascii=False))
        return _EXIT[evidence.status]
    except Exception as exc:
        print(json.dumps({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]}, ensure_ascii=False))
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
