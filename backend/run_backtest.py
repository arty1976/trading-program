"""P8H fixture-only deterministic backtest CLI."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

if __name__ == "__main__" or not __package__:
    parent_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)

from backend.backtest.engine import BacktestEngine, load_backtest_inputs
from backend.backtest.manifest import write_backtest_manifest
from backend.backtest.models import BacktestConfig, assert_backtest_safe
from backend.backtest.report import export_backtest_json, render_backtest_markdown


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P8H deterministic fixture-only backtest")
    parser.add_argument("--config-json", required=True)
    parser.add_argument("--data-dir", required=True)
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
        assert_backtest_safe(document)
        config_payload = document.get("backtest_config", document) if isinstance(document, dict) else document
        config = BacktestConfig.model_validate(config_payload)
        inputs = load_backtest_inputs(args.data_dir, config)
        result = BacktestEngine().run(config, inputs)
        write_backtest_manifest(args.manifest_path, result)
        if args.output_json:
            target = Path(args.output_json)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(export_backtest_json(result), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        if args.output_md:
            target = Path(args.output_md)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(render_backtest_markdown(result), encoding="utf-8")
        _emit(
            {
                "status": result.status.value,
                "backtest_id": result.backtest_id,
                "trade_count": result.trade_count,
                "total_return_pct": str(result.total_return_pct),
                "max_drawdown": str(result.max_drawdown),
                "output_fingerprint": result.output_fingerprint,
                "network_calls": 0,
                "submitted": False,
                "oms_submit_attempted": False,
            }
        )
        return 0
    except Exception as exc:
        _emit({"status": "ERROR", "error": type(exc).__name__, "reason": str(exc)[:300]})
        return _classify_error(exc)


def main() -> None:
    raise SystemExit(run_cli(build_parser().parse_args()))


if __name__ == "__main__":
    main()
