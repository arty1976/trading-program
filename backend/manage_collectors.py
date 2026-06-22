"""Fixture-first P5A collector contract CLI with opt-in real-smoke guards."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import date
from pathlib import Path
from typing import Any

if __name__ == "__main__" or not __package__:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

from backend.data.collector_manifest import write_collector_manifest
from backend.data.collectors import (
    CollectorAuthError,
    CollectorMode,
    CollectorNetworkError,
    CollectorRateLimitError,
    CollectorSchemaError,
    DartDisclosureCollector,
    DartFinancialStatementCollector,
    KRXDailyPriceCollector,
    KRXListedStockCollector,
)
from backend.logging_utils import mask_string


_COLLECTORS = {
    "krx-listed": KRXListedStockCollector,
    "krx-daily": KRXDailyPriceCollector,
    "dart-disclosures": DartDisclosureCollector,
    "dart-financials": DartFinancialStatementCollector,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="P5A Data Collector Contract CLI")
    parser.add_argument("--collector", choices=sorted(_COLLECTORS), required=True)
    parser.add_argument("--fixture")
    parser.add_argument("--date", type=date.fromisoformat)
    parser.add_argument("--symbol")
    parser.add_argument("--real-smoke", action="store_true")
    parser.add_argument("--confirm-real-data-smoke", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write-manifest", action="store_true")
    parser.add_argument(
        "--manifest-root",
        default="artifacts/collector_runs",
        help=argparse.SUPPRESS,
    )
    return parser


async def async_main(args: argparse.Namespace, *, settings: Any | None = None) -> int:
    if args.real_smoke and not args.confirm_real_data_smoke:
        return _error(
            "Real data smoke requires --confirm-real-data-smoke",
            args.json,
            2,
        )
    if not args.real_smoke and not args.fixture:
        return _error("Fixture/mock mode requires --fixture", args.json, 2)
    if args.confirm_real_data_smoke and not args.real_smoke:
        return _error(
            "--confirm-real-data-smoke requires --real-smoke",
            args.json,
            2,
        )

    mode = CollectorMode.REAL_SMOKE if args.real_smoke else CollectorMode.FIXTURE
    if args.real_smoke and settings is None:
        from backend.config import get_settings

        settings = get_settings()
    collector = _COLLECTORS[args.collector](
        mode=mode,
        fixture_path=args.fixture,
        real_smoke_confirmed=args.confirm_real_data_smoke,
        settings=settings,
    )
    try:
        result = await collector.collect(target_date=args.date, symbol=args.symbol)
        manifest_path = None
        if args.write_manifest:
            manifest_path = write_collector_manifest(
                result.manifest,
                artifact_root=args.manifest_root,
            )
        return _emit_result(result, manifest_path=manifest_path, json_output=args.json)
    except CollectorAuthError as exc:
        return _error(str(exc), args.json, 3)
    except CollectorSchemaError as exc:
        return _error(str(exc), args.json, 4)
    except (CollectorNetworkError, CollectorRateLimitError) as exc:
        return _error(str(exc), args.json, 1)
    except Exception as exc:
        return _error(
            f"Collector runtime failed: {type(exc).__name__}",
            args.json,
            1,
        )


def _emit_result(result, *, manifest_path: Path | None, json_output: bool) -> int:
    payload = {
        "collector_name": result.collector_name.value,
        "mode": result.mode.value,
        "status": result.status.value,
        "record_count": len(result.records),
        "warning_count": len(result.warnings),
        "error_count": len(result.errors),
        "schema_version": result.schema_version,
        "input_fingerprint": result.input_fingerprint,
        "output_fingerprint": result.output_fingerprint,
        "is_stale": result.is_stale,
        "network_calls": result.network_calls,
        "manifest_path": str(manifest_path) if manifest_path else None,
        "real_smoke_confirmed": result.manifest.real_smoke_confirmed,
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True))
    else:
        print(
            f"{payload['collector_name']} {payload['status']} "
            f"records={payload['record_count']} warnings={payload['warning_count']} "
            f"network_calls={payload['network_calls']}"
        )
        if manifest_path:
            print(f"manifest={manifest_path}")
    return 0


def _error(message: str, json_output: bool, exit_code: int) -> int:
    safe = mask_string(message)
    payload = {"error": safe, "exit_code": exit_code, "network_calls": 0}
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True))
    else:
        print(f"ERROR: {safe}", file=sys.stderr)
    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
