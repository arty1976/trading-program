"""Explicit operator CLI for the KIS real-account read-only smoke check."""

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
from backend.execution.broker_adapter import BrokerAdapterPurpose
from backend.execution.kis_adapter import create_kis_adapter, run_kis_read_only_smoke
from backend.logging_utils import mask_string


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run an explicitly confirmed KIS real read-only smoke check"
    )
    parser.add_argument(
        "--confirm-real-read-only",
        action="store_true",
        help="Confirm that the operator intends to call only real-account read APIs",
    )
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser


async def async_main(*, confirmed: bool, json_output: bool = False) -> int:
    if not confirmed:
        return _emit_error(
            "--confirm-real-read-only is required",
            json_output=json_output,
            exit_code=2,
        )

    previous_logging_disable = logging.root.manager.disable
    if json_output:
        logging.disable(logging.CRITICAL)
    try:
        settings = get_settings()
        if settings.LIVE_AUTO_ENABLED or settings.KIS_REAL_ORDER_ENABLED:
            return _emit_error(
                "Unsafe release flags are enabled; read-only smoke refused",
                json_output=json_output,
                exit_code=3,
            )
        adapter = create_kis_adapter(
            purpose=BrokerAdapterPurpose.READ_ONLY_SMOKE,
            settings=settings,
        )
        result = await run_kis_read_only_smoke(adapter)
    except Exception as exc:
        return _emit_error(
            f"KIS read-only smoke failed: {type(exc).__name__}",
            json_output=json_output,
            exit_code=1,
        )
    finally:
        if json_output:
            logging.disable(previous_logging_disable)

    payload = {
        "status": result.status,
        "checked_at": result.checked_at.isoformat(),
        "environment": result.environment,
        "position_count": result.position_count,
        "open_order_count": result.open_order_count,
        "order_submission_enabled": False,
    }
    if json_output:
        print(json.dumps(payload, ensure_ascii=True, indent=2))
    else:
        print("KIS REAL READ-ONLY SMOKE: PASS")
        print(f"Positions: {result.position_count}; Open orders: {result.open_order_count}")
        print("Order submission enabled: NO")
    return 0


def _emit_error(message: str, *, json_output: bool, exit_code: int) -> int:
    safe_message = mask_string(message)
    if json_output:
        print(
            json.dumps(
                {"status": "ERROR", "error": safe_message, "exit_code": exit_code},
                ensure_ascii=True,
            )
        )
    else:
        print(f"[ERROR] {safe_message}", file=sys.stderr)
    return exit_code


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(
        async_main(
            confirmed=args.confirm_real_read_only,
            json_output=args.json,
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
