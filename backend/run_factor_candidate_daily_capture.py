"""P8X CLI: plan and run daily P5C dual-write captures with operator monitoring."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.backtest.factor_scoring import FactorScoringPolicy
from backend.portfolio.factor_candidate_daily_capture_contracts import (
    assert_daily_capture_payload_safe,
)
from backend.portfolio.factor_candidate_daily_capture_export import (
    export_daily_capture_monitoring_json,
    render_daily_capture_monitoring_markdown,
)
from backend.portfolio.factor_candidate_daily_capture_models import (
    DailyCaptureMonitoringStatus,
    DailyCaptureRunMode,
)
from backend.portfolio.factor_candidate_daily_capture_orchestrator import (
    DailyCaptureRequest,
    run_daily_capture_monitoring,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    ShadowComparisonPolicy,
)
from backend.portfolio.factor_engine_validation_models import FactorInputRow


KST = ZoneInfo("Asia/Seoul")

_EXIT = {
    DailyCaptureMonitoringStatus.MONITORING_OK: 0,
    DailyCaptureMonitoringStatus.MONITORING_PLANNED: 0,
    DailyCaptureMonitoringStatus.MONITORING_BREACH_FLAGGED: 1,
    DailyCaptureMonitoringStatus.MONITORING_ATTENTION: 1,
}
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
            "P8X daily P5C dual-write capture orchestration and monitoring "
            "(no candidate selection replacement)"
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        item = sub.add_parser(name, help=f"{name} the daily capture window")
        item.add_argument("--plan-json", required=True)
        item.add_argument("--policy-json", required=True)
        item.add_argument("--journal-path", required=True)
        item.add_argument("--store-path", required=True)
        item.add_argument("--capture-manifest-path")
        item.add_argument("--report-path")
        item.add_argument("--summary-manifest-path")
        item.add_argument("--comparison-policy-json")
        item.add_argument("--expected-policy-fingerprint")
        item.add_argument("--output-json")
        item.add_argument("--output-md")
        item.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8X_JSON_OBJECT_REQUIRED")
    assert_daily_capture_payload_safe(document)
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
    return 3


def _requests(document: dict[str, Any]) -> dict[date, DailyCaptureRequest]:
    requests: dict[date, DailyCaptureRequest] = {}
    for key, value in (document.get("requests") or {}).items():
        as_of = date.fromisoformat(key)
        rows = [FactorInputRow.model_validate(item) for item in value.get("rows", [])]
        requests[as_of] = DailyCaptureRequest(
            as_of_date=as_of,
            rows=rows,
            legacy_scores=value.get("legacy_scores"),
        )
    return requests


def run_cli(args: argparse.Namespace) -> int:
    try:
        plan_document = _load(args.plan_json)
        expected_days = [
            date.fromisoformat(item)
            for item in plan_document.get("expected_trading_days", [])
        ]
        requests = _requests(plan_document)
        policy_document = _load(args.policy_json)
        policy = FactorScoringPolicy.model_validate(
            policy_document.get("factor_scoring_policy", policy_document)
        )
        comparison_policy = None
        if args.comparison_policy_json:
            document = _load(args.comparison_policy_json)
            comparison_policy = ShadowComparisonPolicy.model_validate(
                document.get("shadow_comparison_policy", document)
            )
        run_mode = (
            DailyCaptureRunMode.EXECUTE
            if args.command == "run"
            else DailyCaptureRunMode.PLAN
        )
        summary = run_daily_capture_monitoring(
            run_mode=run_mode,
            expected_trading_days=expected_days,
            requests=requests,
            policy=policy,
            journal_state=replay_ranking_activation_journal(args.journal_path),
            store_path=args.store_path,
            now=datetime.now(KST),
            capture_manifest_path=args.capture_manifest_path,
            report_path=args.report_path,
            summary_manifest_path=args.summary_manifest_path,
            comparison_policy=comparison_policy,
            expected_policy_fingerprint=args.expected_policy_fingerprint,
        )
        payload = export_daily_capture_monitoring_json(summary)
        if args.output_json:
            _write(
                args.output_json,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            )
        if args.output_md:
            _write(args.output_md, render_daily_capture_monitoring_markdown(summary))
        if args.json or not (args.output_json or args.output_md):
            _emit(payload)
        return _EXIT[summary.monitoring_status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
