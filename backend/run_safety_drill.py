"""CLI for the P3-12 offline production-safety contract drill."""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

from backend.config import get_settings
from backend.logging_utils import mask_string
from backend.operations.safety_drill import DrillStatus, ProductionSafetyDrill


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the offline P3-12 production-safety contract drill"
    )
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser


async def async_main(*, json_output: bool = False) -> int:
    previous_logging_disable = logging.root.manager.disable
    if json_output:
        logging.disable(logging.CRITICAL)
    try:
        report = await ProductionSafetyDrill(settings=get_settings()).run()
    except Exception as exc:
        message = mask_string(f"Safety drill failed: {type(exc).__name__}")
        if json_output:
            print(json.dumps({"status": "ERROR", "error": message}, ensure_ascii=True))
        else:
            print(f"[ERROR] {message}", file=sys.stderr)
        return 1
    finally:
        if json_output:
            logging.disable(previous_logging_disable)

    payload = report.model_dump(mode="json")
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, indent=2))
    else:
        print(
            f"P3-12 OFFLINE SAFETY DRILL: {report.status} "
            f"({len(report.scenarios)} scenarios)"
        )
        for scenario in report.scenarios:
            print(f"[{scenario.status}] {scenario.scenario_id}: {scenario.observed_outcome}")
        print("Release authorized: NO")
        print("Network calls: 0; Order API calls: 0")
        for warning in report.warnings:
            print(f"WARNING: {warning}")
    return 0 if report.status == DrillStatus.PASS else 1


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(async_main(json_output=args.json))


if __name__ == "__main__":
    raise SystemExit(main())
