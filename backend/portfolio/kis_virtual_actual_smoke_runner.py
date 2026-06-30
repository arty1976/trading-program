"""P6J runner: one approval-gated actual KIS virtual read-only smoke attempt.

The runner contacts a read-only query source AT MOST once, and only when the
operator both confirmed the run and the prior P6I evidence is APPROVED.  It
maps every outcome (rate limit, auth failure, market closed, empty balance,
network error) to safe failure evidence and never touches an order, hashkey,
signing, or cash-order endpoint.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any

from backend.utils.exceptions import (
    APIConnectionError,
    AuthenticationError,
    KISRateLimitError,
    KISResponseError,
)
from backend.portfolio.models import assert_portfolio_state_safe
from backend.portfolio.kis_virtual_readonly_smoke import KisVirtualReadonlyQuerySource
from backend.portfolio.kis_virtual_state_models import KisVirtualReadonlySmokeResult
from backend.portfolio.kis_virtual_state_models import (
    kis_virtual_readonly_result_fingerprint,
)
from backend.portfolio.kis_virtual_actual_smoke_models import (
    ActualSmokeFailureReason,
    ActualSmokeStatus,
    KisVirtualActualSmokeResult,
    kis_virtual_actual_smoke_fingerprint,
)


class KisVirtualActualSmokeError(RuntimeError):
    """Raised only for unrecoverable misconfiguration before any KIS contact."""


async def run_actual_kis_virtual_readonly_smoke(
    *,
    query_source: KisVirtualReadonlyQuerySource | None,
    approved: bool,
    confirmed: bool,
    approved_smoke_result_id: str,
    readiness_pack_id: str,
    readiness_decision_id: str | None,
    operator_name: str,
    now: datetime,
) -> KisVirtualActualSmokeResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise KisVirtualActualSmokeError("ACTUAL_SMOKE_TIME_NOT_TIMEZONE_AWARE")
    if not operator_name or not operator_name.strip():
        raise KisVirtualActualSmokeError("ACTUAL_SMOKE_OPERATOR_REQUIRED")

    common = {
        "approved_smoke_result_id": approved_smoke_result_id,
        "readiness_pack_id": readiness_pack_id,
        "readiness_decision_id": readiness_decision_id,
        "operator_name": operator_name.strip(),
        "now": now,
    }

    # Fail-closed gates: never contact KIS unless explicitly confirmed and approved.
    if not confirmed:
        return _gate_failure(ActualSmokeFailureReason.NOT_CONFIRMED, confirmed=False, **common)
    if not approved:
        return _gate_failure(
            ActualSmokeFailureReason.APPROVAL_NOT_GRANTED, confirmed=True, **common
        )

    if query_source is None:
        raise KisVirtualActualSmokeError("ACTUAL_SMOKE_SOURCE_MISSING")
    if getattr(query_source, "environment", None) != "virtual":
        raise KisVirtualActualSmokeError("ACTUAL_SMOKE_ENVIRONMENT_NOT_VIRTUAL")

    network_calls = 0
    try:
        positions = await query_source.read_positions()
        network_calls = 1
        open_orders = await query_source.read_open_orders()
        network_calls = 2
    except Exception as exc:  # noqa: BLE001 - classified into safe failure evidence
        return _kis_failure(_classify(exc), network_calls=network_calls, **common)

    safe_positions = [
        {"symbol": str(item.get("symbol")), "held_shares": int(item.get("held_shares", 0))}
        for item in positions
    ]
    try:
        assert_portfolio_state_safe(safe_positions)
    except ValueError:
        return _kis_failure(
            ActualSmokeFailureReason.UNEXPECTED, network_calls=network_calls, **common
        )

    position_count = len(positions)
    open_order_count = len(open_orders)
    if position_count == 0 and open_order_count == 0:
        return _kis_failure(
            ActualSmokeFailureReason.EMPTY_BALANCE, network_calls=network_calls, **common
        )

    source_query_fingerprint = _sha256(
        {
            "positions": sorted(safe_positions, key=lambda row: row["symbol"]),
            "open_order_count": open_order_count,
        }
    )
    return _build_result(
        status=ActualSmokeStatus.PASS,
        failure_reason=None,
        confirmed=True,
        contacted_kis=True,
        position_count=position_count,
        open_order_count=open_order_count,
        network_calls=network_calls,
        source_query_fingerprint=source_query_fingerprint,
        **common,
    )


def build_recordable_smoke_result(
    result: KisVirtualActualSmokeResult,
    *,
    now: datetime,
) -> KisVirtualReadonlySmokeResult:
    """Mint a P6H REAL smoke result so a PASS attempt can be stored in P6I."""
    if result.status is not ActualSmokeStatus.PASS:
        raise KisVirtualActualSmokeError("ACTUAL_SMOKE_NOT_RECORDABLE")
    payload = {
        "environment": "virtual",
        "mode": "REAL",
        "status": "PASS",
        "readiness_pack_id": result.readiness_pack_id,
        "readiness_decision_id": result.readiness_decision_id,
        "as_of_date": now.date().isoformat(),
        "cash_present": False,
        "position_count": result.position_count,
        "pending_order_count": result.open_order_count,
        "portfolio_state_status": None,
        "portfolio_state_fingerprint": None,
        "source_query_fingerprint": result.source_query_fingerprint,
        "reason_codes": ["KIS_VIRTUAL_READONLY_PASS"],
        "network_calls": result.network_calls,
        "oms_submit_attempted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = kis_virtual_readonly_result_fingerprint(payload)
    return KisVirtualReadonlySmokeResult(
        result_id="KVS-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        checked_at=now,
        portfolio_state_status=None,
        **{k: v for k, v in payload.items() if k != "portfolio_state_status"},
    )


def _classify(exc: Exception) -> ActualSmokeFailureReason:
    if isinstance(exc, KISRateLimitError):
        return ActualSmokeFailureReason.RATE_LIMITED
    if isinstance(exc, AuthenticationError):
        return ActualSmokeFailureReason.AUTH_FAILED
    if isinstance(exc, KISResponseError):
        message = str(exc).lower()
        if "closed" in message or "휴장" in message:
            return ActualSmokeFailureReason.MARKET_CLOSED
        return ActualSmokeFailureReason.KIS_RESPONSE_ERROR
    if isinstance(exc, APIConnectionError):
        message = str(exc).lower()
        if "auth" in message or "token" in message:
            return ActualSmokeFailureReason.AUTH_FAILED
        return ActualSmokeFailureReason.NETWORK_ERROR
    return ActualSmokeFailureReason.UNEXPECTED


def _gate_failure(
    reason: ActualSmokeFailureReason,
    *,
    confirmed: bool,
    approved_smoke_result_id: str,
    readiness_pack_id: str,
    readiness_decision_id: str | None,
    operator_name: str,
    now: datetime,
) -> KisVirtualActualSmokeResult:
    fingerprint = _sha256(
        {
            "reason": reason.value,
            "approved_smoke_result_id": approved_smoke_result_id,
            "confirmed": confirmed,
        }
    )
    return _build_result(
        status=ActualSmokeStatus.FAILED,
        failure_reason=reason,
        confirmed=confirmed,
        contacted_kis=False,
        position_count=0,
        open_order_count=0,
        network_calls=0,
        source_query_fingerprint=fingerprint,
        approved_smoke_result_id=approved_smoke_result_id,
        readiness_pack_id=readiness_pack_id,
        readiness_decision_id=readiness_decision_id,
        operator_name=operator_name,
        now=now,
    )


def _kis_failure(
    reason: ActualSmokeFailureReason,
    *,
    network_calls: int,
    approved_smoke_result_id: str,
    readiness_pack_id: str,
    readiness_decision_id: str | None,
    operator_name: str,
    now: datetime,
) -> KisVirtualActualSmokeResult:
    fingerprint = _sha256(
        {
            "reason": reason.value,
            "approved_smoke_result_id": approved_smoke_result_id,
            "network_calls": max(network_calls, 1),
        }
    )
    return _build_result(
        status=ActualSmokeStatus.FAILED,
        failure_reason=reason,
        confirmed=True,
        contacted_kis=True,
        position_count=0,
        open_order_count=0,
        network_calls=max(network_calls, 1),
        source_query_fingerprint=fingerprint,
        approved_smoke_result_id=approved_smoke_result_id,
        readiness_pack_id=readiness_pack_id,
        readiness_decision_id=readiness_decision_id,
        operator_name=operator_name,
        now=now,
    )


def _build_result(
    *,
    status: ActualSmokeStatus,
    failure_reason: ActualSmokeFailureReason | None,
    confirmed: bool,
    contacted_kis: bool,
    position_count: int,
    open_order_count: int,
    network_calls: int,
    source_query_fingerprint: str,
    approved_smoke_result_id: str,
    readiness_pack_id: str,
    readiness_decision_id: str | None,
    operator_name: str,
    now: datetime,
) -> KisVirtualActualSmokeResult:
    payload = {
        "environment": "virtual",
        "approved_smoke_result_id": approved_smoke_result_id,
        "readiness_pack_id": readiness_pack_id,
        "readiness_decision_id": readiness_decision_id,
        "operator_name": operator_name,
        "confirmed": confirmed,
        "contacted_kis": contacted_kis,
        "status": status.value,
        "failure_reason": failure_reason.value if failure_reason else None,
        "position_count": position_count,
        "open_order_count": open_order_count,
        "network_calls": network_calls,
        "source_query_fingerprint": source_query_fingerprint,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    output_fingerprint = kis_virtual_actual_smoke_fingerprint(payload)
    return KisVirtualActualSmokeResult(
        attempt_id="KVA-" + output_fingerprint[:24],
        output_fingerprint=output_fingerprint,
        checked_at=now,
        status=status,
        failure_reason=failure_reason,
        **{
            key: value
            for key, value in payload.items()
            if key not in {"status", "failure_reason"}
        },
    )


def _sha256(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
