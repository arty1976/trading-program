"""P8T CLI for the no-submit candidate-ranking rollout readiness promotion gate."""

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

from backend.portfolio.factor_candidate_ranking_rollout_contracts import (
    assert_ranking_rollout_payload_safe,
    ranking_rollout_p8q_plan_from_document,
    ranking_rollout_p8r_execution_from_document,
    ranking_rollout_p8s_source_from_document,
)
from backend.portfolio.factor_candidate_ranking_rollout_export import (
    export_candidate_ranking_rollout_json,
    render_candidate_ranking_rollout_markdown,
)
from backend.portfolio.factor_candidate_ranking_rollout_gate import (
    build_candidate_ranking_rollout_gate,
)
from backend.portfolio.factor_candidate_ranking_rollout_manifest import (
    write_candidate_ranking_rollout_manifest,
)
from backend.portfolio.factor_candidate_ranking_rollout_models import (
    CandidateRankingRolloutGateConfig,
    CandidateRankingRolloutStatus,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    CandidateRankingRolloutStatus.RANKING_ROLLOUT_READY_CANDIDATE: 0,
    CandidateRankingRolloutStatus.REVIEW_ONLY: 0,
    CandidateRankingRolloutStatus.RANKING_ROLLOUT_BLOCKED: 1,
    CandidateRankingRolloutStatus.FAIL: 1,
    CandidateRankingRolloutStatus.NOT_READY: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8T candidate-ranking rollout readiness promotion gate (no submit)"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--p8s-review-json", required=True)
    parser.add_argument("--p8r-execution-json", required=True)
    parser.add_argument("--p8q-plan-json")
    parser.add_argument("--manifest-path")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8T_JSON_OBJECT_REQUIRED")
    assert_ranking_rollout_payload_safe(document)
    return document


def _config(path: str) -> CandidateRankingRolloutGateConfig:
    document = _load(path)
    payload = document.get("candidate_ranking_rollout_gate_config", document)
    return CandidateRankingRolloutGateConfig.model_validate(payload)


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
            "no_submit",
        )
    ):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        config = _config(args.config_json)
        p8s_source = ranking_rollout_p8s_source_from_document(_load(args.p8s_review_json))
        p8r_evidence = ranking_rollout_p8r_execution_from_document(
            _load(args.p8r_execution_json)
        )
        p8q_plan = (
            ranking_rollout_p8q_plan_from_document(_load(args.p8q_plan_json))
            if args.p8q_plan_json
            else None
        )
        evidence = build_candidate_ranking_rollout_gate(
            p8s_source,
            p8r_evidence,
            config,
            now=datetime.now(KST),
            p8q_plan=p8q_plan,
        )
        payload = export_candidate_ranking_rollout_json(evidence)
        if args.manifest_path:
            write_candidate_ranking_rollout_manifest(args.manifest_path, evidence)
        if args.output_json:
            _write(
                args.output_json,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            )
        if args.output_md:
            _write(args.output_md, render_candidate_ranking_rollout_markdown(evidence))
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
