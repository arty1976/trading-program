"""P8P CLI for read-only multi-day candidate shadow aggregation."""

from __future__ import annotations

import argparse
import asyncio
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

from backend.db import get_db_session
from backend.portfolio.factor_candidate_shadow_multiday_aggregator import (
    aggregate_candidate_shadow_multiday,
)
from backend.portfolio.factor_candidate_shadow_multiday_contracts import (
    assert_candidate_shadow_multiday_payload_safe,
)
from backend.portfolio.factor_candidate_shadow_multiday_export import (
    export_candidate_shadow_multiday_json,
    render_candidate_shadow_multiday_markdown,
)
from backend.portfolio.factor_candidate_shadow_multiday_manifest import (
    write_candidate_shadow_multiday_manifest,
)
from backend.portfolio.factor_candidate_shadow_multiday_models import (
    CandidateShadowMultidayAggregationConfig,
    CandidateShadowMultidayStatus,
)
from backend.portfolio.factor_candidate_shadow_repository import CandidateShadowRepository


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    CandidateShadowMultidayStatus.STAGED_ROLLOUT_CANDIDATE: 0,
    CandidateShadowMultidayStatus.REVIEW_ONLY: 0,
    CandidateShadowMultidayStatus.STAGED_ROLLOUT_BLOCKED: 1,
    CandidateShadowMultidayStatus.FAIL: 1,
    CandidateShadowMultidayStatus.NOT_READY: 2,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8P no-submit multi-day candidate shadow rollout aggregation"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--manifest-path")
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _load_config(path: str) -> CandidateShadowMultidayAggregationConfig:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    assert_candidate_shadow_multiday_payload_safe(document)
    if not isinstance(document, dict):
        raise ValueError("P8P_CONFIG_OBJECT_REQUIRED")
    payload = document.get("candidate_shadow_multiday_config", document)
    return CandidateShadowMultidayAggregationConfig.model_validate(payload)


def _write(path: str, content: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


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


def _emit(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False))


async def run_cli(args: argparse.Namespace) -> int:
    try:
        config = _load_config(args.config_json)
        async with get_db_session() as session:
            evidence = await aggregate_candidate_shadow_multiday(
                CandidateShadowRepository(session),
                config,
                now=datetime.now(KST),
            )
        payload = export_candidate_shadow_multiday_json(evidence)
        if args.manifest_path:
            write_candidate_shadow_multiday_manifest(args.manifest_path, evidence)
        if args.output_json:
            _write(
                args.output_json,
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            )
        if args.output_md:
            _write(args.output_md, render_candidate_shadow_multiday_markdown(evidence))
        if args.json or not (args.output_json or args.output_md):
            _emit(payload)
        return _EXIT[evidence.status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _error_code(exc)


def main() -> None:
    raise SystemExit(asyncio.run(run_cli(build_parser().parse_args())))


if __name__ == "__main__":
    main()
