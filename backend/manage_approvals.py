import argparse
import asyncio
import json
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))

from sqlalchemy import select, update

from backend.db.models.trade import OperatorApproval
from backend.db.session import get_session
from backend.logging_utils import get_logger, mask_string
from backend.trading.approval_gate import (
    approve_operator_request,
    reject_operator_request,
)

logger = get_logger("manage_approvals")
KST = ZoneInfo("Asia/Seoul")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Operator Approval Management CLI")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--list-pending",
        action="store_true",
        help="List all pending approval requests",
    )
    group.add_argument(
        "--approve", metavar="APPROVAL_ID", help="Approve the specified request"
    )
    group.add_argument(
        "--reject", metavar="APPROVAL_ID", help="Reject the specified request"
    )
    parser.add_argument(
        "--operator", help="Operator name; required for approve/reject"
    )
    parser.add_argument("--reason", help="Optional decision reason")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    return parser


async def cleanup_expired_requests(now: datetime | None = None) -> int:
    """Atomically expire every stale PENDING request."""
    now_kst = _as_kst(now or datetime.now(KST))
    async with get_session() as session:
        result = await session.execute(
            update(OperatorApproval)
            .where(
                OperatorApproval.status == "PENDING",
                OperatorApproval.valid_until < now_kst,
            )
            .values(
                status="EXPIRED",
                reason="Expired (auto-cleanup)",
                updated_at=now_kst,
            )
        )
        expired_count = max(result.rowcount or 0, 0)
    if expired_count:
        logger.info("Expired %s stale operator approval request(s).", expired_count)
    return expired_count


async def async_main(args: argparse.Namespace) -> int:
    try:
        if (args.approve or args.reject) and not _valid_operator(args.operator):
            return _emit_error(
                "--operator is required and must be at most 50 characters.",
                json_output=args.json,
                exit_code=2,
            )

        await cleanup_expired_requests()

        if args.list_pending:
            return await _list_pending(json_output=args.json)

        approval_id = (args.approve or args.reject or "").strip()
        if not approval_id:
            return _emit_error(
                "approval_id must not be empty",
                json_output=args.json,
                exit_code=2,
            )

        try:
            if args.approve:
                record = await approve_operator_request(
                    approval_id=approval_id,
                    operator_name=args.operator,
                    reason=args.reason,
                )
            else:
                record = await reject_operator_request(
                    approval_id=approval_id,
                    operator_name=args.operator,
                    reason=args.reason,
                )
        except ValueError as exc:
            return _emit_error(
                f"State rule violation: {exc}",
                json_output=args.json,
                exit_code=3,
            )

        output = {
            "approval_id": record.approval_id,
            "status": record.status,
            "operator_name": record.operator_name,
            "reason": record.reason,
            "decided_at": _as_kst(record.updated_at).isoformat(),
        }
        if args.json:
            print(json.dumps(output, ensure_ascii=True, indent=2))
        else:
            print(
                f"[SUCCESS] Approval request {record.approval_id} has been "
                f"{record.status} by operator '{record.operator_name}'."
            )
            if record.reason:
                print(f"Reason: {record.reason}")
        logger.info(
            "Operator approval %s changed to %s by %s.",
            record.approval_id,
            record.status,
            record.operator_name,
        )
        return 0
    except Exception as exc:
        logger.error("Operator approval CLI failed: %s", mask_string(exc))
        return _emit_error(
            f"Runtime/DB Error: {mask_string(exc)}",
            json_output=args.json,
            exit_code=1,
        )


async def _list_pending(*, json_output: bool) -> int:
    now_kst = datetime.now(KST)
    async with get_session() as session:
        result = await session.execute(
            select(OperatorApproval)
            .where(OperatorApproval.status == "PENDING")
            .order_by(OperatorApproval.valid_until, OperatorApproval.id)
        )
        records = list(result.scalars())

        rows = []
        for record in records:
            valid_until = _as_kst(record.valid_until)
            rows.append(
                {
                    "approval_id": record.approval_id,
                    "order_intent_id": record.order_intent_id,
                    "client_order_id": record.client_order_id,
                    "symbol": record.symbol,
                    "side": record.side,
                    "decision": record.decision,
                    "quantity": record.quantity,
                    "price": _json_decimal(record.price),
                    "notional_value": _json_decimal(record.notional_value),
                    "status": record.status,
                    "valid_until": valid_until.isoformat(),
                    "seconds_left": max(
                        0, int((valid_until - now_kst).total_seconds())
                    ),
                    "reason": record.reason,
                }
            )

    if json_output:
        print(json.dumps(rows, ensure_ascii=True, indent=2))
        return 0
    if not rows:
        print("No pending approval requests found.")
        return 0

    print("=" * 108)
    print(
        f"{'Approval ID':<25} | {'Symbol':<8} | {'Side':<6} | {'Qty':>8} | "
        f"{'Price':>14} | {'Notional':>16} | {'Time Left':>10}"
    )
    print("=" * 108)
    for row in rows:
        print(
            f"{row['approval_id']:<25} | {row['symbol']:<8} | {row['side']:<6} | "
            f"{row['quantity']:>8} | {Decimal(row['price']):>14,.1f} | "
            f"{Decimal(row['notional_value']):>16,.1f} | "
            f"{str(row['seconds_left']) + 's':>10}"
        )
    print("=" * 108)
    print(f"Total {len(rows)} pending approval request(s) found.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2

    if (args.approve or args.reject) and not _valid_operator(args.operator):
        return _emit_error(
            "--operator is required and must be at most 50 characters.",
            json_output=args.json,
            exit_code=2,
        )

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    return asyncio.run(async_main(args))


def _emit_error(message: str, *, json_output: bool, exit_code: int) -> int:
    safe_message = mask_string(message)
    if json_output:
        print(
            json.dumps(
                {"error": safe_message, "exit_code": exit_code}, ensure_ascii=True
            )
        )
    else:
        print(f"[ERROR] {safe_message}", file=sys.stderr)
    return exit_code


def _valid_operator(operator_name: str | None) -> bool:
    return bool(operator_name and operator_name.strip() and len(operator_name.strip()) <= 50)


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)


def _json_decimal(value: Any) -> str:
    return format(Decimal(value), "f")


if __name__ == "__main__":
    raise SystemExit(main())
