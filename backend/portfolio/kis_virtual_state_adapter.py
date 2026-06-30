"""P6H adapter: KIS virtual read-only readout -> P5G PortfolioStateSnapshot.

The adapter never performs network/OMS/order/hashkey activity.  It validates a
redacted readout fail-closed and then reuses the existing, tested
:class:`PortfolioStateBuilder` to emit a P5G snapshot, so weights, freshness,
cash, position, and pending invariants are enforced exactly as in P5G.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from pydantic import ValidationError

from backend.portfolio.fixture_loader import PortfolioStateProviderResult
from backend.portfolio.models import (
    PortfolioStatePolicy,
    PortfolioStateSnapshot,
    assert_portfolio_state_safe,
)
from backend.portfolio.state_builder import (
    PortfolioStateBuildError,
    PortfolioStateBuilder,
)
from backend.portfolio.kis_virtual_state_models import (
    KIS_VIRTUAL_READONLY_SCHEMA_VERSION,
    KisVirtualReadonlyReasonCode,
    KisVirtualReadout,
)


WEIGHT_QUANTUM = Decimal("0.00000001")


class KisVirtualStateAdapterError(RuntimeError):
    """Fail-closed adapter error carrying a P6H reason code."""

    def __init__(self, reason: KisVirtualReadonlyReasonCode, detail: str = "") -> None:
        self.reason = reason
        super().__init__(f"{reason.value}:{detail}" if detail else reason.value)


class KisVirtualPortfolioStateAdapter:
    def __init__(self, policy: PortfolioStatePolicy | None = None) -> None:
        self.policy = policy or PortfolioStatePolicy()
        self._builder = PortfolioStateBuilder(self.policy)

    def to_portfolio_state(
        self,
        readout_payload: dict[str, Any],
        *,
        as_of_date: date,
        now: datetime,
    ) -> PortfolioStateSnapshot:
        self._assert_safe(readout_payload)

        if not isinstance(readout_payload, dict):
            raise KisVirtualStateAdapterError(
                KisVirtualReadonlyReasonCode.SCHEMA_MISMATCH, "readout must be an object"
            )
        environment = readout_payload.get("environment", "virtual")
        if environment != "virtual":
            raise KisVirtualStateAdapterError(
                KisVirtualReadonlyReasonCode.ENVIRONMENT_NOT_VIRTUAL, str(environment)
            )
        if not readout_payload.get("cash"):
            raise KisVirtualStateAdapterError(KisVirtualReadonlyReasonCode.MISSING_CASH)

        try:
            readout = KisVirtualReadout.model_validate(readout_payload)
        except ValidationError as exc:
            reason = (
                KisVirtualReadonlyReasonCode.MISSING_CASH
                if _mentions_field(exc, "cash")
                else KisVirtualReadonlyReasonCode.SCHEMA_MISMATCH
            )
            raise KisVirtualStateAdapterError(reason, str(exc)[:200]) from exc

        if readout.network_calls != 0:
            raise KisVirtualStateAdapterError(KisVirtualReadonlyReasonCode.NETWORK_FORBIDDEN)

        provider_payload = self._translate(readout)
        provider_result = PortfolioStateProviderResult(
            payload=provider_payload,
            input_fingerprint=_input_fingerprint(readout, self.policy),
            network_calls=0,
        )
        try:
            return self._builder.build(
                provider_result=provider_result,
                as_of_date=as_of_date,
                now=now,
            )
        except PortfolioStateBuildError as exc:
            raise KisVirtualStateAdapterError(_map_build_error(exc), str(exc)[:200]) from exc

    @staticmethod
    def _assert_safe(payload: Any) -> None:
        try:
            assert_portfolio_state_safe(payload)
        except ValueError as exc:
            reason = (
                KisVirtualReadonlyReasonCode.RAW_BROKER_PAYLOAD
                if "Raw" in str(exc)
                else KisVirtualReadonlyReasonCode.SENSITIVE_FIELD_PRESENT
            )
            raise KisVirtualStateAdapterError(reason, str(exc)[:200]) from exc

    def _translate(self, readout: KisVirtualReadout) -> dict[str, Any]:
        observed_at = readout.observed_at.isoformat()
        total_equity = readout.cash.total_equity_krw

        positions: list[dict[str, Any]] = []
        sector_weights: dict[str, Decimal] = {}
        theme_weights: dict[str, Decimal] = {}
        gross_exposure = Decimal("0")
        for item in readout.positions:
            weight = _quantize(item.market_value_krw / total_equity)
            if item.held_shares > 0 and item.market_value_krw <= 0:
                raise KisVirtualStateAdapterError(
                    KisVirtualReadonlyReasonCode.INVALID_POSITION, item.symbol
                )
            positions.append(
                {
                    "symbol": item.symbol,
                    "name": item.name,
                    "held_shares": item.held_shares,
                    "market_value_krw": str(item.market_value_krw),
                    "current_weight": str(weight),
                    "sector": item.sector,
                    "theme": item.theme,
                    "updated_at": observed_at,
                }
            )
            gross_exposure += weight
            sector_weights[item.sector] = sector_weights.get(item.sector, Decimal("0")) + weight
            theme_weights[item.theme] = theme_weights.get(item.theme, Decimal("0")) + weight

        cash_weight = _quantize(readout.cash.total_cash_krw / total_equity)
        cash_payload = {
            "currency": "KRW",
            "available_cash_krw": str(readout.cash.available_cash_krw),
            "settled_cash_krw": str(readout.cash.settled_cash_krw),
            "total_cash_krw": str(readout.cash.total_cash_krw),
            "total_equity_krw": str(total_equity),
            "cash_weight": str(cash_weight),
            "updated_at": observed_at,
        }

        pending = self._translate_pending(readout)
        exposures_payload = {
            "gross_exposure": str(min(Decimal("1"), gross_exposure)),
            "cash_weight": str(cash_weight),
            "sector_weights": {key: str(min(Decimal("1"), val)) for key, val in sector_weights.items()},
            "theme_weights": {key: str(min(Decimal("1"), val)) for key, val in theme_weights.items()},
            "updated_at": observed_at,
        }
        daily_usage_payload = {
            "as_of_date": readout.as_of_date.isoformat(),
            "used_order_count": 0,
            "max_order_count": self.policy.max_daily_order_count,
            "used_gross_buy_weight": "0",
            "max_gross_buy_weight": str(self.policy.max_daily_gross_buy_weight),
            "used_notional_krw": "0",
            "max_notional_krw": str(self.policy.max_daily_notional_krw),
        }
        return {
            "as_of_date": readout.as_of_date.isoformat(),
            "state_timestamp": observed_at,
            "cash": cash_payload,
            "positions": positions,
            "pending_orders": pending,
            "exposures": exposures_payload,
            "daily_usage": daily_usage_payload,
        }

    def _translate_pending(self, readout: KisVirtualReadout) -> list[dict[str, Any]]:
        counts = Counter(item.symbol for item in readout.pending_orders)
        if any(count > self.policy.max_pending_per_symbol for count in counts.values()):
            raise KisVirtualStateAdapterError(
                KisVirtualReadonlyReasonCode.PENDING_ORDER_MISMATCH, "per-symbol pending limit"
            )
        pending: list[dict[str, Any]] = []
        for item in readout.pending_orders:
            pending.append(
                {
                    "client_intent_ref": item.client_intent_ref,
                    "symbol": item.symbol,
                    "side": item.side.value,
                    "remaining_shares": item.remaining_shares,
                    "status": item.status,
                    "created_at": item.created_at.isoformat(),
                    "valid_until": item.valid_until.isoformat() if item.valid_until else None,
                }
            )
        return pending


def _quantize(value: Decimal) -> Decimal:
    return Decimal(value).quantize(WEIGHT_QUANTUM, rounding=ROUND_HALF_UP)


def _mentions_field(exc: ValidationError, field: str) -> bool:
    return any(field in [str(loc) for loc in error.get("loc", ())] for error in exc.errors())


def _map_build_error(exc: PortfolioStateBuildError) -> KisVirtualReadonlyReasonCode:
    message = str(exc)
    if "STALE" in message:
        return KisVirtualReadonlyReasonCode.STALE_DATA
    if "CASH" in message:
        return KisVirtualReadonlyReasonCode.MISSING_CASH
    if "POSITION_INVALID" in message or "EXPOSURE" in message:
        return KisVirtualReadonlyReasonCode.INVALID_POSITION
    if "PENDING" in message:
        return KisVirtualReadonlyReasonCode.PENDING_ORDER_MISMATCH
    if "NETWORK" in message:
        return KisVirtualReadonlyReasonCode.NETWORK_FORBIDDEN
    return KisVirtualReadonlyReasonCode.SCHEMA_MISMATCH


def _input_fingerprint(readout: KisVirtualReadout, policy: PortfolioStatePolicy) -> str:
    payload = {
        "schema_version": KIS_VIRTUAL_READONLY_SCHEMA_VERSION,
        "source_query_fingerprint": readout.source_query_fingerprint,
        "as_of_date": readout.as_of_date.isoformat(),
        "observed_at": readout.observed_at.isoformat(),
        "policy": policy.model_dump(mode="json"),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
