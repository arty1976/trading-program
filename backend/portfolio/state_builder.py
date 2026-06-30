"""Build validated P5G portfolio state snapshots from fixture/mock input."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from backend.deterministic_ids import deterministic_evidence_id
from backend.portfolio.fixture_loader import PortfolioStateProviderResult
from backend.portfolio.models import (
    PORTFOLIO_STATE_SCHEMA_VERSION,
    CashSnapshot,
    DailyUsageSnapshot,
    ExposureSnapshot,
    PendingOrderSnapshot,
    PortfolioStateManifest,
    PortfolioStatePolicy,
    PortfolioStateReasonCode,
    PortfolioStateSnapshot,
    PortfolioStateStatus,
    PositionSnapshot,
    assert_portfolio_state_safe,
)


KST = ZoneInfo("Asia/Seoul")


class PortfolioStateBuildError(RuntimeError):
    """Raised when a portfolio state fixture must fail closed."""


class PortfolioStateBuilder:
    def __init__(self, policy: PortfolioStatePolicy | None = None) -> None:
        self.policy = policy or PortfolioStatePolicy()

    def build(
        self,
        *,
        provider_result: PortfolioStateProviderResult,
        as_of_date: date,
        now: datetime | None = None,
    ) -> PortfolioStateSnapshot:
        created_at = (now or datetime.now(KST)).astimezone(KST)
        payload = provider_result.payload
        assert_portfolio_state_safe(payload)
        if provider_result.network_calls != 0 or self.policy.allow_network_calls:
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.STATE_NETWORK_FORBIDDEN.value
            )
        self._precheck_payload(payload=payload, as_of_date=as_of_date, now=created_at)

        snapshot_id = deterministic_evidence_id(
            "PST",
            as_of_date,
            {
                "provider_input": provider_result.input_fingerprint,
                "policy": self.policy.model_dump(mode="json"),
            },
        )
        try:
            state_timestamp = _parse_datetime(payload["state_timestamp"])
            cash = CashSnapshot.model_validate(payload["cash"])
            positions = [
                PositionSnapshot.model_validate(item)
                for item in payload.get("positions", [])
            ]
            pending_orders = [
                PendingOrderSnapshot.model_validate(item)
                for item in payload.get("pending_orders", [])
            ]
            exposures = ExposureSnapshot.model_validate(payload["exposures"])
            daily_usage = DailyUsageSnapshot.model_validate(payload["daily_usage"])
        except (KeyError, ValidationError, ValueError) as exc:
            raise PortfolioStateBuildError(
                f"{PortfolioStateReasonCode.STATE_INPUT_MISSING.value}:{exc}"
            ) from exc

        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            state_timestamp=state_timestamp,
            cash=cash,
            positions=positions,
            pending_orders=pending_orders,
            exposures=exposures,
            daily_usage=daily_usage,
            policy=self.policy,
        )
        reason_counts = Counter([PortfolioStateReasonCode.PORTFOLIO_STATE_PASS.value])
        manifest = PortfolioStateManifest(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=PortfolioStateStatus.PASS,
            input_fingerprint=provider_result.input_fingerprint,
            output_fingerprint=output_fingerprint,
            position_count=len(positions),
            pending_order_count=len(pending_orders),
            reason_counts=dict(sorted(reason_counts.items())),
            policy=self.policy.model_dump(mode="json"),
            network_calls=provider_result.network_calls,
        )
        snapshot = PortfolioStateSnapshot(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            state_timestamp=state_timestamp,
            created_at=created_at,
            status=PortfolioStateStatus.PASS,
            cash=cash,
            positions=positions,
            pending_orders=pending_orders,
            exposures=exposures,
            daily_usage=daily_usage,
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )
        assert_portfolio_state_safe(snapshot.model_dump(mode="json"))
        return snapshot

    def _precheck_payload(
        self,
        *,
        payload: dict[str, Any],
        as_of_date: date,
        now: datetime,
    ) -> None:
        if payload.get("as_of_date") != as_of_date.isoformat():
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.STATE_INPUT_STALE.value
            )
        state_timestamp = _parse_datetime(payload.get("state_timestamp"))
        if now - state_timestamp > timedelta(minutes=self.policy.max_state_age_minutes):
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.STATE_INPUT_STALE.value
            )
        cash = payload.get("cash") or {}
        if Decimal(str(cash.get("available_cash_krw", "0"))) < 0:
            raise PortfolioStateBuildError(PortfolioStateReasonCode.CASH_NEGATIVE.value)
        if Decimal(str(cash.get("total_cash_krw", "0"))) < 0:
            raise PortfolioStateBuildError(PortfolioStateReasonCode.CASH_NEGATIVE.value)
        for position in payload.get("positions", []):
            if int(position.get("held_shares", 0)) < 0:
                raise PortfolioStateBuildError(
                    PortfolioStateReasonCode.POSITION_INVALID.value
                )
            if Decimal(str(position.get("current_weight", "0"))) > self.policy.max_position_weight:
                raise PortfolioStateBuildError(
                    PortfolioStateReasonCode.POSITION_INVALID.value
                )
        pending_counts = Counter(
            str(item.get("symbol")) for item in payload.get("pending_orders", [])
        )
        if any(count > self.policy.max_pending_per_symbol for count in pending_counts.values()):
            raise PortfolioStateBuildError(PortfolioStateReasonCode.PENDING_CONFLICT.value)
        daily_usage = payload.get("daily_usage") or {}
        if int(daily_usage.get("used_order_count", 0)) > self.policy.max_daily_order_count:
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
            )
        if Decimal(str(daily_usage.get("used_gross_buy_weight", "0"))) > self.policy.max_daily_gross_buy_weight:
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
            )
        if Decimal(str(daily_usage.get("used_notional_krw", "0"))) > self.policy.max_daily_notional_krw:
            raise PortfolioStateBuildError(
                PortfolioStateReasonCode.DAILY_USAGE_EXCEEDED.value
            )
        exposures = payload.get("exposures") or {}
        for weight in (exposures.get("sector_weights") or {}).values():
            if Decimal(str(weight)) > self.policy.max_sector_weight:
                raise PortfolioStateBuildError(
                    PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
                )
        for weight in (exposures.get("theme_weights") or {}).values():
            if Decimal(str(weight)) > self.policy.max_theme_weight:
                raise PortfolioStateBuildError(
                    PortfolioStateReasonCode.EXPOSURE_LIMIT_EXCEEDED.value
                )


def _parse_datetime(value: Any) -> datetime:
    if not isinstance(value, str):
        raise ValueError("state_timestamp is required")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("state_timestamp must be timezone-aware")
    return parsed.astimezone(KST)


def _output_fingerprint(
    *,
    as_of_date: date,
    state_timestamp: datetime,
    cash: CashSnapshot,
    positions: list[PositionSnapshot],
    pending_orders: list[PendingOrderSnapshot],
    exposures: ExposureSnapshot,
    daily_usage: DailyUsageSnapshot,
    policy: PortfolioStatePolicy,
) -> str:
    payload = {
        "schema_version": PORTFOLIO_STATE_SCHEMA_VERSION,
        "as_of_date": as_of_date.isoformat(),
        "state_timestamp": state_timestamp.isoformat(),
        "cash": cash.model_dump(mode="json"),
        "positions": [
            item.model_dump(mode="json")
            for item in sorted(positions, key=lambda row: row.symbol)
        ],
        "pending_orders": [
            item.model_dump(mode="json")
            for item in sorted(pending_orders, key=lambda row: (row.symbol, row.client_intent_ref))
        ],
        "exposures": exposures.model_dump(mode="json"),
        "daily_usage": daily_usage.model_dump(mode="json"),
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
