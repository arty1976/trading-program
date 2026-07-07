"""P8W CLI: capture the P5C legacy + adopted dual-write into the P8V store."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.backtest.factor_scoring import FactorScoringPolicy
from backend.portfolio.factor_candidate_dualwrite_capture_contracts import (
    assert_dualwrite_capture_payload_safe,
)
from backend.portfolio.factor_candidate_dualwrite_capture_export import (
    export_dualwrite_capture_json,
    render_dualwrite_capture_markdown,
)
from backend.portfolio.factor_candidate_dualwrite_capture_manifest import (
    write_dualwrite_capture_manifest,
)
from backend.portfolio.factor_candidate_dualwrite_capture_runner import (
    capture_p5c_dualwrite,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowComparisonPolicy,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


KST = ZoneInfo("Asia/Seoul")

_NOT_READY_MARKERS = (
    "p8w_shadow_not_active",
    "p8w_adoption_binding_mismatch",
)
_BLOCKED_MARKERS = (
    "p8w_policy_fingerprint_mismatch",
    "p8w_legacy_capture_incomplete",
    "p8w_row_date_mismatch",
    "p8w_cross_section_too_small",
    "p8w_manifest",
    "p8v_store",
    "p8v_side_mismatch",
    "p8v_date_mismatch",
    "p8v_activation_binding_mismatch",
    "p8u_journal",
)
_UNSAFE_MARKERS = (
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
    "forbidden",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "P8W P5C dual-write capture bridge "
            "(legacy selection stays authoritative; shadow store only)"
        )
    )
    parser.add_argument("--journal-path", required=True)
    parser.add_argument("--store-path", required=True)
    parser.add_argument("--as-of-date", required=True)
    parser.add_argument("--rows-json", required=True)
    parser.add_argument("--policy-json", required=True)
    parser.add_argument("--legacy-scores-json")
    parser.add_argument("--expected-policy-fingerprint")
    parser.add_argument("--comparison-policy-json")
    parser.add_argument("--report-path")
    parser.add_argument("--manifest-path")
    parser.add_argument("--skip-compare", action="store_true")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8W_JSON_OBJECT_REQUIRED")
    assert_dualwrite_capture_payload_safe(document)
    return document


def _write(path: str, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def _error_code(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in _UNSAFE_MARKERS):
        return 4
    if any(marker in message for marker in _BLOCKED_MARKERS):
        return 1
    if any(marker in message for marker in _NOT_READY_MARKERS):
        return 2
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        journal_state = replay_ranking_activation_journal(args.journal_path)
        rows = [
            FactorInputRow.model_validate(item)
            for item in _load(args.rows_json).get("rows", [])
        ]
        policy_document = _load(args.policy_json)
        policy = FactorScoringPolicy.model_validate(
            policy_document.get("factor_scoring_policy", policy_document)
        )
        legacy_scores = None
        if args.legacy_scores_json:
            document = _load(args.legacy_scores_json)
            legacy_scores = {
                str(symbol): Decimal(str(score))
                for symbol, score in document.get("legacy_scores", {}).items()
            }
        comparison_policy = None
        if args.comparison_policy_json:
            document = _load(args.comparison_policy_json)
            comparison_policy = ShadowComparisonPolicy.model_validate(
                document.get("shadow_comparison_policy", document)
            )
        evidence, report = capture_p5c_dualwrite(
            as_of_date=date.fromisoformat(args.as_of_date),
            rows=rows,
            policy=policy,
            journal_state=journal_state,
            store_path=args.store_path,
            now=datetime.now(KST),
            legacy_scores=legacy_scores,
            expected_policy_fingerprint=args.expected_policy_fingerprint,
            report_path=args.report_path,
            comparison_policy=comparison_policy,
            run_compare=not args.skip_compare,
        )
        if args.manifest_path:
            write_dualwrite_capture_manifest(args.manifest_path, evidence)
        payload = export_dualwrite_capture_json(evidence)
        if args.output_json:
            _write(
                args.output_json,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            )
        if args.output_md:
            _write(args.output_md, render_dualwrite_capture_markdown(evidence))
        if args.json or not (args.output_json or args.output_md):
            _emit(payload)
        if report is not None and report.status.value == "SHADOW_BREACH_CANDIDATE":
            return 1
        return 0
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
