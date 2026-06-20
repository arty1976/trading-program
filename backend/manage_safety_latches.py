"""Authenticated operator CLI for durable safety-latch inspection and reset."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

if __name__ == "__main__" or not __package__:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)

from backend.risk.safety_latch import (
    DurableSafetyLatchService,
    SafetyLatchError,
    SafetyLatchType,
    authenticate_safety_control,
)
from backend.security.masking import mask_string


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Manage durable runtime safety latches")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--status", action="store_true")
    action.add_argument("--reset", choices=[item.value for item in SafetyLatchType])
    parser.add_argument("--operator")
    parser.add_argument("--reason")
    parser.add_argument("--json", action="store_true")
    return parser.parse_args()


async def async_main() -> int:
    args = parse_args()
    service = DurableSafetyLatchService()
    try:
        if args.status:
            snapshots = await service.read_all()
            payload = {
                item.value: {
                    "state": snapshot.state.value,
                    "reason": snapshot.reason,
                    "tripped_at": (
                        snapshot.tripped_at.isoformat() if snapshot.tripped_at else None
                    ),
                    "version": snapshot.version,
                }
                for item, snapshot in snapshots.items()
            }
        else:
            if not args.operator or not args.reason:
                print("ERROR: --operator and --reason are required", file=sys.stderr)
                return 2
            control = authenticate_safety_control(
                operator_name=args.operator,
                raw_token=os.environ.get("SAFETY_CONTROL_TOKEN"),
            )
            snapshot = await service.reset(
                args.reset,
                control=control,
                reason=args.reason,
            )
            payload = {
                "latch_type": snapshot.latch_type.value,
                "state": snapshot.state.value,
                "version": snapshot.version,
            }
    except (SafetyLatchError, ValueError) as exc:
        print(f"ERROR: {mask_string(exc)}", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(payload, ensure_ascii=True, sort_keys=True))
    else:
        print(payload)
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
