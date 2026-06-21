"""Safe one-shot management CLI for the operational alert outbox."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from typing import Any

if __name__ == "__main__" or not __package__:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

from backend.alerts.alert_models import AlertPayload, AlertSeverity
from backend.alerts.alert_outbox import AlertOutboxService
from backend.alerts.alert_worker import process_pending_alerts
from backend.alerts.telegram_transport import FakeTelegramTransport, TelegramTransport
from backend.logging_utils import mask_string


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Operational Alert Management CLI")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--list-pending", action="store_true")
    action.add_argument("--list-failed", action="store_true")
    action.add_argument("--process-once", action="store_true")
    action.add_argument("--send-test", action="store_true")
    parser.add_argument("--confirm-real-telegram", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--limit", type=int, default=100)
    return parser


async def async_main(args: argparse.Namespace) -> int:
    try:
        if not 1 <= args.limit <= 1000:
            return _error("--limit must be between 1 and 1000", args.json, 2)

        service = AlertOutboxService()
        if args.list_pending or args.list_failed:
            records = (
                await service.list_pending_alerts(args.limit)
                if args.list_pending
                else await service.list_failed_alerts(args.limit)
            )
            return _emit_records(records, json_output=args.json)

        payload = AlertPayload(
            event_type="TELEGRAM_TEST_ALERT",
            severity=AlertSeverity.INFO,
            title="Telegram alert smoke test",
            message="Operational alert delivery boundary test",
            dedupe_key=None,
            details={"source": "manage_alerts"},
        )

        if args.send_test and not args.confirm_real_telegram:
            result = await FakeTelegramTransport().send_alert(payload)
            return _emit_result(
                {
                    "status": result.status.value,
                    "success": result.success,
                    "dry_run": True,
                    "network_calls": 0,
                },
                json_output=args.json,
                exit_code=0,
            )

        if not args.confirm_real_telegram:
            return _error(
                "Real alert processing requires --confirm-real-telegram",
                args.json,
                2,
            )

        from backend.config import get_settings

        settings = get_settings()
        if not (
            settings.TELEGRAM_ALERTS_ENABLED
            and settings.TELEGRAM_BOT_TOKEN
            and settings.TELEGRAM_CHAT_ID
        ):
            return _error("Real Telegram configuration is incomplete", args.json, 2)

        transport = TelegramTransport(settings=settings, confirmed=True)
        if args.send_test:
            result = await transport.send_alert(payload)
            return _emit_result(
                {"status": result.status.value, "success": result.success},
                json_output=args.json,
                exit_code=0 if result.success else 3,
            )

        summary = await process_pending_alerts(
            transport,
            limit=args.limit,
            outbox_service=service,
        )
        return _emit_result(
            summary.model_dump(),
            json_output=args.json,
            exit_code=0 if summary.failed == 0 else 3,
        )
    except Exception as exc:
        return _error(f"Runtime/DB Error: {mask_string(exc)}", args.json, 1)


def _emit_records(records: list[Any], *, json_output: bool) -> int:
    rows = [
        {
            "alert_id": record.alert_id,
            "severity": record.severity,
            "event_type": record.event_type,
            "status": record.status,
            "title": record.title,
            "attempts": record.attempts,
            "max_attempts": record.max_attempts,
            "next_attempt_at": (
                record.next_attempt_at.isoformat() if record.next_attempt_at else None
            ),
            "last_error": record.last_error,
        }
        for record in records
    ]
    if json_output:
        print(json.dumps(rows, ensure_ascii=True, sort_keys=True))
    elif not rows:
        print("No matching alert records found.")
    else:
        for row in rows:
            print(
                f"{row['alert_id']} {row['severity']} {row['status']} "
                f"{row['event_type']} attempts={row['attempts']}/{row['max_attempts']}"
            )
    return 0


def _emit_result(data: dict[str, Any], *, json_output: bool, exit_code: int) -> int:
    if json_output:
        print(json.dumps(data, ensure_ascii=True, sort_keys=True))
    else:
        print(data)
    return exit_code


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
