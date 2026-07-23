"""CLI for P9Y authorized dual-write capture closeout."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_closeout_runner import (
    DualWriteCaptureCloseoutError,
    close_dual_write_capture,
)
from backend.portfolio.factor_candidate_ranking_activation_manifest import (
    RankingActivationJournalState,
)
from backend.portfolio.factor_candidate_shadow_dual_write_capture_readiness_models import (
    DualWriteCapturePrerequisites,
    StoredShadowDualWriteCaptureReadiness,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P9Y close a verified authorized dual-write capture lineage"
    )
    parser.add_argument("--stored-readiness-json", required=True)
    parser.add_argument("--prerequisites-json", required=True)
    parser.add_argument("--live-activation-state-json", required=True)
    parser.add_argument("--authorization-journal-path", required=True)
    parser.add_argument("--apply-journal-path", required=True)
    parser.add_argument("--capture-manifest-path", required=True)
    parser.add_argument("--store-path", required=True)
    parser.add_argument("--report-path", required=True)
    parser.add_argument("--p9x-manifest-path", required=True)
    parser.add_argument("--closeout-journal-path", required=True)
    parser.add_argument("--closeout-manifest-path", required=True)
    parser.add_argument("--now", required=True)
    parser.add_argument("--p9x-verified-at")
    parser.add_argument("--export-json-path")
    parser.add_argument("--export-markdown-path")
    return parser


async def run_cli(args: argparse.Namespace) -> int:
    try:
        now = _parse_aware(args.now)
        evidence = close_dual_write_capture(
            stored_readiness=StoredShadowDualWriteCaptureReadiness.model_validate(
                _read_json(args.stored_readiness_json)
            ),
            prerequisites=DualWriteCapturePrerequisites.model_validate(
                _read_json(args.prerequisites_json)
            ),
            live_activation_state=RankingActivationJournalState.model_validate(
                _read_json(args.live_activation_state_json)
            ),
            authorization_journal_path=args.authorization_journal_path,
            apply_journal_path=args.apply_journal_path,
            capture_manifest_path=args.capture_manifest_path,
            store_path=args.store_path,
            report_path=args.report_path,
            p9x_manifest_path=args.p9x_manifest_path,
            closeout_journal_path=args.closeout_journal_path,
            closeout_manifest_path=args.closeout_manifest_path,
            now=now,
            p9x_verified_at=(
                now if args.p9x_verified_at is None else _parse_aware(args.p9x_verified_at)
            ),
            export_json_path=args.export_json_path,
            export_markdown_path=args.export_markdown_path,
        )
        print(json.dumps(evidence.model_dump(mode="json"), ensure_ascii=True))
        return 0
    except DualWriteCaptureCloseoutError as exc:
        print(str(exc))
        return 1


def _read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _parse_aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise DualWriteCaptureCloseoutError("P9Y_NOW_MUST_BE_AWARE")
    return parsed


def main() -> int:
    return asyncio.run(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
