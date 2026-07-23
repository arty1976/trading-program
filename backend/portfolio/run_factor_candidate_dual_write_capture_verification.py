"""CLI for P9X authorized dual-write capture verification."""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime
from pathlib import Path

from backend.portfolio.factor_candidate_dual_write_capture_verification_export import (
    atomic_write_json,
    atomic_write_text,
    export_dual_write_capture_verification_json,
    render_dual_write_capture_verification_markdown,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_models import (
    DualWriteCaptureVerificationStatus,
)
from backend.portfolio.factor_candidate_dual_write_capture_verification_runner import (
    DualWriteCaptureVerificationError,
    verify_and_record_dual_write_capture_apply,
    verify_dual_write_capture_apply,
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
        description="P9X read-only authorized dual-write capture verification"
    )
    parser.add_argument("--stored-readiness-json", required=True)
    parser.add_argument("--prerequisites-json", required=True)
    parser.add_argument("--live-activation-state-json", required=True)
    parser.add_argument("--authorization-journal-path", required=True)
    parser.add_argument("--apply-journal-path", required=True)
    parser.add_argument("--capture-manifest-path", required=True)
    parser.add_argument("--store-path", required=True)
    parser.add_argument("--report-path", required=True)
    parser.add_argument("--now", required=True)
    parser.add_argument("--verification-manifest-path")
    parser.add_argument("--export-json-path")
    parser.add_argument("--export-markdown-path")
    return parser


async def run_cli(args: argparse.Namespace) -> int:
    try:
        kwargs = {
            "stored_readiness": StoredShadowDualWriteCaptureReadiness.model_validate(
                _read_json(args.stored_readiness_json)
            ),
            "prerequisites": DualWriteCapturePrerequisites.model_validate(
                _read_json(args.prerequisites_json)
            ),
            "live_activation_state": RankingActivationJournalState.model_validate(
                _read_json(args.live_activation_state_json)
            ),
            "authorization_journal_path": args.authorization_journal_path,
            "apply_journal_path": args.apply_journal_path,
            "capture_manifest_path": args.capture_manifest_path,
            "store_path": args.store_path,
            "report_path": args.report_path,
            "verified_at": _parse_aware(args.now),
        }
        if args.verification_manifest_path:
            evidence = verify_and_record_dual_write_capture_apply(
                verification_manifest_path=args.verification_manifest_path,
                export_json_path=args.export_json_path,
                export_markdown_path=args.export_markdown_path,
                **kwargs,
            )
        else:
            evidence = verify_dual_write_capture_apply(**kwargs)
            if args.export_json_path:
                atomic_write_json(
                    args.export_json_path,
                    export_dual_write_capture_verification_json(evidence),
                )
            if args.export_markdown_path:
                atomic_write_text(
                    args.export_markdown_path,
                    render_dual_write_capture_verification_markdown(evidence),
                )
        print(json.dumps(evidence.model_dump(mode="json"), ensure_ascii=True))
        return 0 if evidence.status is DualWriteCaptureVerificationStatus.VERIFIED else 1
    except DualWriteCaptureVerificationError as exc:
        print(str(exc))
        return 1


def _read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _parse_aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise DualWriteCaptureVerificationError("P9X_NOW_MUST_BE_AWARE")
    return parsed


def main() -> int:
    return asyncio.run(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
