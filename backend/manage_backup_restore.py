"""Safe CLI for P4C backup evidence and post-restore interlock markers."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

if __name__ == "__main__" or not __package__:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

from backend.execution.reconciliation_evidence import (
    has_pending_post_restore_reconciliation,
)
from backend.logging_utils import mask_string
from backend.operations.backup_restore import (
    create_verified_backup,
    load_verified_evidence,
)
from backend.operations.recovery_guard import RecoveryGuardService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Create verified DB backups or record a completed restore"
    )
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--create-verify", action="store_true")
    action.add_argument("--record-restore-completed", action="store_true")
    action.add_argument("--status", action="store_true")
    parser.add_argument("--backup-path")
    parser.add_argument("--evidence-path")
    parser.add_argument("--operator")
    parser.add_argument("--confirm-restored-database", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


async def async_main(args: argparse.Namespace) -> int:
    try:
        if args.create_verify:
            if not args.backup_path or not args.evidence_path:
                return _error(
                    "--backup-path and --evidence-path are required",
                    args.json,
                    2,
                )
            from backend.config import get_settings

            report = await asyncio.to_thread(
                create_verified_backup,
                database_url=get_settings().DATABASE_URL,
                backup_path=args.backup_path,
                evidence_path=args.evidence_path,
            )
            return _emit(report.model_dump(mode="json"), args.json)

        service = RecoveryGuardService()
        if args.status:
            latest = await service.latest_restore()
            pending = await has_pending_post_restore_reconciliation()
            return _emit(
                {
                    "latest_restore": asdict(latest) if latest else None,
                    "fresh_reconciliation_required": pending,
                    "release_authorized": False,
                },
                args.json,
            )

        if not args.confirm_restored_database:
            return _error(
                "Recording a restore requires --confirm-restored-database",
                args.json,
                2,
            )
        if not args.evidence_path or not args.operator:
            return _error(
                "--evidence-path and --operator are required",
                args.json,
                2,
            )
        report = await asyncio.to_thread(load_verified_evidence, args.evidence_path)
        marker = await service.record_restore_completed(
            evidence_id=report.evidence_id,
            database_backend=report.database_backend,
            backup_sha256=report.backup_sha256,
            recorded_by=args.operator,
        )
        return _emit(
            {
                "restore": asdict(marker),
                "fresh_reconciliation_required": True,
                "release_authorized": False,
            },
            args.json,
        )
    except Exception as exc:
        return _error(
            f"Backup/restore operation failed: {mask_string(exc)}",
            args.json,
            1,
        )


def _emit(payload: dict[str, Any], json_output: bool) -> int:
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True, default=str))
    else:
        print(payload)
    return 0


def _error(message: str, json_output: bool, exit_code: int) -> int:
    safe = mask_string(message)
    if json_output:
        print(json.dumps({"error": safe, "exit_code": exit_code}, ensure_ascii=True))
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
