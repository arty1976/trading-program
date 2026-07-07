"""P8V CLI: record dual-write ranking outputs and build daily comparison reports."""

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

from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    replay_ranking_activation_journal,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_builder import (
    build_shadow_daily_comparison_report,
    build_shadow_ranking_output_record,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_contracts import (
    assert_shadow_dualwrite_payload_safe,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_export import (
    export_shadow_daily_comparison_json,
    export_shadow_ranking_output_json,
    render_shadow_daily_comparison_markdown,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_manifest import (
    find_previous_adopted_output,
    find_shadow_ranking_output,
    write_shadow_daily_comparison,
    write_shadow_ranking_output,
)
from backend.portfolio.factor_candidate_shadow_dualwrite_models import (
    RankingOutputEntry,
    RankingOutputSide,
    ShadowComparisonPolicy,
    ShadowDailyComparisonStatus,
)


KST = ZoneInfo("Asia/Seoul")

_NOT_READY_MARKERS = (
    "p8v_shadow_not_active",
    "p8v_record_missing",
)
_BLOCKED_MARKERS = (
    "p8v_side_mismatch",
    "p8v_date_mismatch",
    "p8v_activation_binding_mismatch",
    "p8v_previous_record_invalid",
    "p8v_store_duplicate_day_side",
    "p8v_store_idempotency_conflict",
    "p8v_store_corrupt",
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
            "P8V shadow dual-write store and daily comparison report "
            "(legacy ranking stays authoritative; no candidate selection replacement)"
        )
    )
    sub = parser.add_subparsers(dest="command", required=True)

    record = sub.add_parser("record", help="store one side of the dual-write")
    record.add_argument("--journal-path", required=True)
    record.add_argument("--store-path", required=True)
    record.add_argument(
        "--side", required=True, choices=[item.value for item in RankingOutputSide]
    )
    record.add_argument("--as-of-date", required=True)
    record.add_argument("--entries-json", required=True)
    record.add_argument("--json", action="store_true")

    compare = sub.add_parser("compare", help="build the daily comparison report")
    compare.add_argument("--journal-path", required=True)
    compare.add_argument("--store-path", required=True)
    compare.add_argument("--as-of-date", required=True)
    compare.add_argument("--policy-json")
    compare.add_argument("--report-path")
    compare.add_argument("--output-json")
    compare.add_argument("--output-md")
    compare.add_argument("--json", action="store_true")
    return parser


def _load(path: str) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("P8V_JSON_OBJECT_REQUIRED")
    assert_shadow_dualwrite_payload_safe(document)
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


def _run_record(args: argparse.Namespace) -> int:
    journal_state = replay_ranking_activation_journal(args.journal_path)
    document = _load(args.entries_json)
    entries = [
        RankingOutputEntry.model_validate(item)
        for item in document.get("entries", [])
    ]
    record = build_shadow_ranking_output_record(
        side=RankingOutputSide(args.side),
        as_of_date=date.fromisoformat(args.as_of_date),
        entries=entries,
        journal_state=journal_state,
        now=datetime.now(KST),
    )
    write_shadow_ranking_output(args.store_path, record)
    _emit(export_shadow_ranking_output_json(record))
    return 0


def _run_compare(args: argparse.Namespace) -> int:
    journal_state = replay_ranking_activation_journal(args.journal_path)
    as_of = date.fromisoformat(args.as_of_date)
    legacy = find_shadow_ranking_output(
        args.store_path, as_of_date=as_of, side=RankingOutputSide.LEGACY
    )
    adopted = find_shadow_ranking_output(
        args.store_path, as_of_date=as_of, side=RankingOutputSide.ADOPTED_SHADOW
    )
    if legacy is None or adopted is None:
        raise LookupError("P8V_RECORD_MISSING")
    policy = None
    if args.policy_json:
        document = _load(args.policy_json)
        policy = ShadowComparisonPolicy.model_validate(
            document.get("shadow_comparison_policy", document)
        )
    report = build_shadow_daily_comparison_report(
        legacy_record=legacy,
        adopted_record=adopted,
        journal_state=journal_state,
        now=datetime.now(KST),
        policy=policy,
        previous_adopted_record=find_previous_adopted_output(
            args.store_path, before_date=as_of
        ),
    )
    if args.report_path:
        write_shadow_daily_comparison(args.report_path, report)
    payload = export_shadow_daily_comparison_json(report)
    if args.output_json:
        _write(args.output_json, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    if args.output_md:
        _write(args.output_md, render_shadow_daily_comparison_markdown(report))
    if args.json or not (args.output_json or args.output_md):
        _emit(payload)
    return (
        1
        if report.status is ShadowDailyComparisonStatus.SHADOW_BREACH_CANDIDATE
        else 0
    )


def run_cli(args: argparse.Namespace) -> int:
    try:
        if args.command == "record":
            return _run_record(args)
        return _run_compare(args)
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
