"""P8K fixture-only deterministic factor scoring improvement comparison CLI."""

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

from backend.backtest.factor_comparison_engine import run_factor_comparison
from backend.backtest.factor_comparison_manifest import write_factor_comparison_manifest
from backend.backtest.factor_comparison_models import (
    ComparisonStatus,
    FactorComparisonConfig,
    assert_factor_comparison_safe,
)
from backend.backtest.factor_comparison_report import (
    export_factor_comparison_json,
    render_factor_comparison_markdown,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    ComparisonStatus.IMPROVED: 0,
    ComparisonStatus.NOT_IMPROVED: 1,
    ComparisonStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8K deterministic fixture-only factor scoring comparison"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--manifest-path", required=True)
    parser.add_argument("--output-json")
    parser.add_argument("--output-md")
    parser.add_argument("--json", action="store_true")
    return parser


def _emit(value: dict[str, Any]) -> None:
    print(json.dumps(value, ensure_ascii=False))


def _classify_error(exc: Exception) -> int:
    message = str(exc).lower()
    if any(marker in message for marker in ("unsafe", "secret", "token", "raw", "broker_order")):
        return 4
    return 3


def run_cli(args: argparse.Namespace) -> int:
    try:
        document = json.loads(Path(args.config_json).read_text(encoding="utf-8"))
        assert_factor_comparison_safe(document)
        config_payload = (
            document.get("factor_comparison_config", document)
            if isinstance(document, dict)
            else document
        )
        config = FactorComparisonConfig.model_validate(config_payload)
        evidence = run_factor_comparison(config, now=datetime.now(KST))
        write_factor_comparison_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(export_factor_comparison_json(evidence), ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            target = Path(args.output_md)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_factor_comparison_markdown(evidence), encoding="utf-8")
        _emit(
            {
                "status": evidence.status.value,
                "comparison_id": evidence.comparison_id,
                "seed_count": evidence.seed_count,
                "improved_seed_ratio": str(evidence.improved_seed_ratio),
                "mean_oos_sharpe_delta": str(evidence.mean_oos_sharpe_delta),
                "mean_rank_ic_delta": str(evidence.mean_rank_ic_delta),
                "output_fingerprint": evidence.output_fingerprint,
                "network_calls": 0,
                "submitted": False,
                "oms_submit_attempted": False,
            }
        )
        return _EXIT[evidence.status]
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _classify_error(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
