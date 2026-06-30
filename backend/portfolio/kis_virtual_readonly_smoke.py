"""P6H KIS virtual read-only smoke runner.

Gated on a P6G ``VirtualReadinessDecision`` of status READY.  The default path
is fixture/mock only and performs zero network calls.  The real KIS virtual
path is reached solely when an operator passes an explicit confirmation and an
injected read-only query source; even then it touches only balance/open-order
read endpoints and emits safe counts/status/fingerprint — never an order,
hashkey, or cash-order endpoint, and never a raw payload.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from typing import Any, Protocol, runtime_checkable

from backend.paper_trading.promotion_evidence_contracts import (
    assert_virtual_readiness_safe,
)
from backend.paper_trading.promotion_evidence_models import (
    ReadinessStatus,
    VirtualReadinessDecision,
)
from backend.portfolio.models import (
    PortfolioStatePolicy,
    PortfolioStateStatus,
    assert_portfolio_state_safe,
)
from backend.portfolio.kis_virtual_state_adapter import (
    KisVirtualPortfolioStateAdapter,
    KisVirtualStateAdapterError,
)
from backend.portfolio.kis_virtual_state_models import (
    KisVirtualReadonlyReasonCode,
    KisVirtualReadonlySmokeResult,
    KisVirtualReadonlyStatus,
    KisVirtualSmokeMode,
    kis_virtual_readonly_result_fingerprint,
)


class KisVirtualReadonlySmokeError(RuntimeError):
    """Raised only for unrecoverable misconfiguration before any KIS contact."""


@runtime_checkable
class KisVirtualReadonlyQuerySource(Protocol):
    """Read-only KIS virtual query surface; no order/hashkey methods exist."""

    environment: str

    async def read_positions(self) -> list[dict[str, Any]]:
        ...

    async def read_open_orders(self) -> list[dict[str, Any]]:
        ...


async def run_kis_virtual_readonly_smoke(
    *,
    readiness: VirtualReadinessDecision,
    now: datetime,
    as_of_date: date,
    fixture_readout: dict[str, Any] | None = None,
    query_source: KisVirtualReadonlyQuerySource | None = None,
    confirm_real_smoke: bool = False,
    policy: PortfolioStatePolicy | None = None,
) -> KisVirtualReadonlySmokeResult:
    if now.tzinfo is None or now.utcoffset() is None:
        raise KisVirtualReadonlySmokeError("SMOKE_TIME_NOT_TIMEZONE_AWARE")
    try:
        assert_virtual_readiness_safe(readiness)
    except Exception as exc:  # pragma: no cover - readiness is pre-validated
        raise KisVirtualReadonlySmokeError("READINESS_EVIDENCE_INVALID") from exc

    # Fail-closed gate: never contact KIS unless readiness is explicitly READY.
    if readiness.status is not ReadinessStatus.READY or not readiness.kis_virtual_allowed:
        return _build_result(
            readiness=readiness,
            mode=KisVirtualSmokeMode.FIXTURE,
            status=KisVirtualReadonlyStatus.BLOCKED,
            now=now,
            as_of_date=as_of_date,
            cash_present=False,
            position_count=0,
            pending_order_count=0,
            portfolio_state_status=None,
            portfolio_state_fingerprint=None,
            source_query_fingerprint=_blocked_fingerprint(readiness, as_of_date),
            reason_codes=[KisVirtualReadonlyReasonCode.READINESS_NOT_PASS.value],
            network_calls=0,
        )

    if confirm_real_smoke:
        return await _real_smoke(
            readiness=readiness,
            now=now,
            as_of_date=as_of_date,
            query_source=query_source,
        )
    return _fixture_smoke(
        readiness=readiness,
        now=now,
        as_of_date=as_of_date,
        fixture_readout=fixture_readout,
        policy=policy,
    )


def _fixture_smoke(
    *,
    readiness: VirtualReadinessDecision,
    now: datetime,
    as_of_date: date,
    fixture_readout: dict[str, Any] | None,
    policy: PortfolioStatePolicy | None,
) -> KisVirtualReadonlySmokeResult:
    if not fixture_readout:
        return _fixture_failure(
            readiness=readiness,
            now=now,
            as_of_date=as_of_date,
            reason=KisVirtualReadonlyReasonCode.SCHEMA_MISMATCH,
            source_query_fingerprint=_sha256({"fixture": "missing"}),
        )

    source_query_fingerprint = _readout_fingerprint(fixture_readout)
    adapter = KisVirtualPortfolioStateAdapter(policy)
    try:
        snapshot = adapter.to_portfolio_state(
            fixture_readout,
            as_of_date=as_of_date,
            now=now,
        )
    except KisVirtualStateAdapterError as exc:
        return _fixture_failure(
            readiness=readiness,
            now=now,
            as_of_date=as_of_date,
            reason=exc.reason,
            source_query_fingerprint=source_query_fingerprint,
        )

    return _build_result(
        readiness=readiness,
        mode=KisVirtualSmokeMode.FIXTURE,
        status=KisVirtualReadonlyStatus.PASS,
        now=now,
        as_of_date=as_of_date,
        cash_present=True,
        position_count=len(snapshot.positions),
        pending_order_count=len(snapshot.pending_orders),
        portfolio_state_status=snapshot.status,
        portfolio_state_fingerprint=snapshot.output_fingerprint,
        source_query_fingerprint=source_query_fingerprint,
        reason_codes=[KisVirtualReadonlyReasonCode.KIS_VIRTUAL_READONLY_PASS.value],
        network_calls=0,
    )


def _fixture_failure(
    *,
    readiness: VirtualReadinessDecision,
    now: datetime,
    as_of_date: date,
    reason: KisVirtualReadonlyReasonCode,
    source_query_fingerprint: str,
) -> KisVirtualReadonlySmokeResult:
    return _build_result(
        readiness=readiness,
        mode=KisVirtualSmokeMode.FIXTURE,
        status=KisVirtualReadonlyStatus.FAIL,
        now=now,
        as_of_date=as_of_date,
        cash_present=False,
        position_count=0,
        pending_order_count=0,
        portfolio_state_status=None,
        portfolio_state_fingerprint=None,
        source_query_fingerprint=source_query_fingerprint,
        reason_codes=[reason.value],
        network_calls=0,
    )


async def _real_smoke(
    *,
    readiness: VirtualReadinessDecision,
    now: datetime,
    as_of_date: date,
    query_source: KisVirtualReadonlyQuerySource | None,
) -> KisVirtualReadonlySmokeResult:
    def fail(reason: KisVirtualReadonlyReasonCode, network_calls: int = 0):
        return _build_result(
            readiness=readiness,
            mode=KisVirtualSmokeMode.REAL,
            status=KisVirtualReadonlyStatus.FAIL,
            now=now,
            as_of_date=as_of_date,
            cash_present=False,
            position_count=0,
            pending_order_count=0,
            portfolio_state_status=None,
            portfolio_state_fingerprint=None,
            source_query_fingerprint=_sha256({"real": reason.value}),
            reason_codes=[reason.value],
            network_calls=network_calls,
        )

    if query_source is None:
        return fail(KisVirtualReadonlyReasonCode.REAL_SMOKE_SOURCE_MISSING)
    if getattr(query_source, "environment", None) != "virtual":
        return fail(KisVirtualReadonlyReasonCode.ENVIRONMENT_NOT_VIRTUAL)

    network_calls = 0
    try:
        positions = await query_source.read_positions()
        network_calls += 1
        open_orders = await query_source.read_open_orders()
        network_calls += 1
    except Exception:
        return fail(KisVirtualReadonlyReasonCode.REAL_SMOKE_FAILED, network_calls)

    safe_positions = [
        {"symbol": str(item.get("symbol")), "held_shares": int(item.get("held_shares", 0))}
        for item in positions
    ]
    try:
        assert_portfolio_state_safe(safe_positions)
    except ValueError:
        return fail(KisVirtualReadonlyReasonCode.SENSITIVE_FIELD_PRESENT, network_calls)

    source_query_fingerprint = _sha256(
        {
            "positions": sorted(safe_positions, key=lambda row: row["symbol"]),
            "open_order_count": len(open_orders),
        }
    )
    return _build_result(
        readiness=readiness,
        mode=KisVirtualSmokeMode.REAL,
        status=KisVirtualReadonlyStatus.PASS,
        now=now,
        as_of_date=as_of_date,
        cash_present=False,
        position_count=len(positions),
        pending_order_count=len(open_orders),
        portfolio_state_status=None,
        portfolio_state_fingerprint=None,
        source_query_fingerprint=source_query_fingerprint,
        reason_codes=[KisVirtualReadonlyReasonCode.KIS_VIRTUAL_READONLY_PASS.value],
        network_calls=network_calls,
    )


def _build_result(
    *,
    readiness: VirtualReadinessDecision,
    mode: KisVirtualSmokeMode,
    status: KisVirtualReadonlyStatus,
    now: datetime,
    as_of_date: date,
    cash_present: bool,
    position_count: int,
    pending_order_count: int,
    portfolio_state_status: PortfolioStateStatus | None,
    portfolio_state_fingerprint: str | None,
    source_query_fingerprint: str,
    reason_codes: list[str],
    network_calls: int,
) -> KisVirtualReadonlySmokeResult:
    payload = {
        "environment": "virtual",
        "mode": mode.value,
        "status": status.value,
        "readiness_pack_id": readiness.pack_id,
        "readiness_decision_id": readiness.decision_id,
        "as_of_date": as_of_date.isoformat(),
        "cash_present": cash_present,
        "position_count": position_count,
        "pending_order_count": pending_order_count,
        "portfolio_state_status": (
            portfolio_state_status.value if portfolio_state_status is not None else None
        ),
        "portfolio_state_fingerprint": portfolio_state_fingerprint,
        "source_query_fingerprint": source_query_fingerprint,
        "reason_codes": sorted({code.strip().upper() for code in reason_codes if code.strip()}),
        "network_calls": network_calls,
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
        portfolio_state_status=portfolio_state_status,
        **{
            key: value
            for key, value in payload.items()
            if key != "portfolio_state_status"
        },
    )


def _readout_fingerprint(payload: dict[str, Any]) -> str:
    candidate = payload.get("source_query_fingerprint")
    if isinstance(candidate, str) and len(candidate) == 64 and _is_hex(candidate):
        return candidate
    return _sha256(payload)


def _blocked_fingerprint(readiness: VirtualReadinessDecision, as_of_date: date) -> str:
    return _sha256(
        {
            "readiness_decision_id": readiness.decision_id,
            "as_of_date": as_of_date.isoformat(),
            "status": "BLOCKED",
        }
    )


def _is_hex(value: str) -> bool:
    try:
        int(value, 16)
        return True
    except ValueError:
        return False


def _sha256(payload: Any) -> str:
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
