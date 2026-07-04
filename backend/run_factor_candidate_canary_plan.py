"""P8Q CLI for no-submit candidate-scoring canary and rollback design."""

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

from backend.portfolio.factor_candidate_canary_builder import (
    build_candidate_scoring_canary_plan,
)
from backend.portfolio.factor_candidate_canary_contracts import (
    assert_candidate_scoring_canary_payload_safe,
    candidate_shadow_multiday_from_document,
)
from backend.portfolio.factor_candidate_canary_export import (
    export_candidate_scoring_canary_json,
    render_candidate_scoring_canary_markdown,
)
from backend.portfolio.factor_candidate_canary_manifest import (
    write_candidate_scoring_canary_manifest,
)
from backend.portfolio.factor_candidate_canary_models import (
    CandidateScoringCanaryPlanConfig,
    CandidateScoringCanaryStatus,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    CandidateScoringCanaryStatus.CANARY_PLAN_READY: 0,
    CandidateScoringCanaryStatus.DESIGN_ONLY: 0,
    CandidateScoringCanaryStatus.NOT_READY: 2,
    CandidateScoringCanaryStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8Q candidate-scoring canary/rollback design (no submit)"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--source-evidence-json")
    parser.add_argument("--manifest-path")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8Q_JSON_OBJECT_REQUIRED")
    assert_candidate_scoring_canary_payload_safe(document)
    return document


def _config(path: str) -> CandidateScoringCanaryPlanConfig:
    document = _load(path)
    payload = document.get("candidate_scoring_canary_config", document)
    return CandidateScoringCanaryPlanConfig.model_validate(payload)


def _write(path: str, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(
        marker in message
        for marker in (
            "unsafe",
            "secret",
            "token",
            "raw",
            "account",
            "hashkey",
            "tr_id",
            "broker_order_id",
            "submitted",
            "order_endpoint",
        )
    ):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        config = _config(args.config_json)
        source = (
            candidate_shadow_multiday_from_document(_load(args.source_evidence_json))
            if args.source_evidence_json
            else None
        )
        evidence = build_candidate_scoring_canary_plan(
            source,
            config,
            now=datetime.now(KST),
        )
        payload = export_candidate_scoring_canary_json(evidence)
        if args.manifest_path:
            write_candidate_scoring_canary_manifest(args.manifest_path, evidence)
        if args.output_json:
            _write(
                args.output_json,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            )
        if args.output_md:
            _write(args.output_md, render_candidate_scoring_canary_markdown(evidence))
        if args.json or not (args.output_json or args.output_md):
            _emit(payload)
        return _EXIT[evidence.status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
