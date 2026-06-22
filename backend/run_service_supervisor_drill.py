"""CLI for the offline P4C service-supervisor restart drill."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from uuid import uuid4

if __name__ == "__main__" or not __package__:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

from backend.config import get_settings
from backend.logging_utils import mask_string
from backend.operations.service_supervisor_drill import (
    ServiceSupervisorDrill,
    SupervisorDrillStatus,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the offline P4C service-supervisor restart drill"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--evidence-path")
    return parser


async def async_main(args: argparse.Namespace) -> int:
    previous_logging_disable = logging.root.manager.disable
    if args.json:
        logging.disable(logging.CRITICAL)
    try:
        report = await ServiceSupervisorDrill(settings=get_settings()).run()
        payload = report.model_dump(mode="json")
        if args.evidence_path:
            _write_evidence(Path(args.evidence_path), payload)
    except Exception as exc:
        message = mask_string(f"Service supervisor drill failed: {type(exc).__name__}")
        if args.json:
            print(json.dumps({"status": "ERROR", "error": message}))
        else:
            print(f"[ERROR] {message}", file=sys.stderr)
        return 1
    finally:
        if args.json:
            logging.disable(previous_logging_disable)

    if args.json:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True))
    else:
        print(f"P4C SERVICE SUPERVISOR DRILL: {report.status}")
        for scenario in report.scenarios:
            print(f"[{scenario.status}] {scenario.scenario_id}: {scenario.observed_outcome}")
        print("Release authorized: NO")
        print("Network calls: 0; Order API calls: 0; Service manager actions: 0")
    return 0 if report.status == SupervisorDrillStatus.PASS else 1


def _write_evidence(path: Path, payload: dict) -> None:
    path = path.expanduser().resolve()
    if path.exists():
        raise RuntimeError("Evidence path already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
