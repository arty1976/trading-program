"""P8J fixture-only deterministic walk-forward / sensitivity CLI."""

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

from backend.backtest.walkforward_engine import run_walk_forward
from backend.backtest.walkforward_manifest import write_walkforward_manifest
from backend.backtest.walkforward_models import (
    WalkForwardConfig,
    WalkForwardStatus,
    assert_walkforward_safe,
)
from backend.backtest.walkforward_report import (
    export_walkforward_json,
    render_walkforward_markdown,
)


KST = ZoneInfo("Asia/Seoul")
_EXIT = {
    WalkForwardStatus.ROBUST: 0,
    WalkForwardStatus.FRAGILE: 1,
    WalkForwardStatus.FAIL: 3,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="P8J deterministic fixture-only walk-forward robustness"
    )
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--data-dir")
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
        assert_walkforward_safe(document)
        config_payload = (
            document.get("walkforward_config", document)
            if isinstance(document, dict)
            else document
        )
        config = WalkForwardConfig.model_validate(config_payload)
        evidence = run_walk_forward(config, now=datetime.now(KST))
        write_walkforward_manifest(args.manifest_path, evidence)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(export_walkforward_json(evidence), ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            target = Path(args.output_md)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_walkforward_markdown(evidence), encoding="utf-8")
        _emit(
            {
                "status": evidence.status.value,
                "walkforward_id": evidence.walkforward_id,
                "valid_split_count": evidence.valid_split_count,
                "mean_oos_sharpe": str(evidence.mean_oos_sharpe),
                "oos_positive_split_ratio": str(evidence.oos_positive_split_ratio),
                "fragile_axis_count": evidence.fragile_axis_count,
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
