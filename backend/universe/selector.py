"""Fixture-driven universe selection module (P3-T02).

Reads collected fixture data (NormalizedCollectorResult objects from P5A collectors)
and produces the tradable universe (tickers, sectors, metadata). No network calls.
Universe output carries lineage fingerprint from collector stage.
Validates that universe tickers are a subset of collector output.
Fail-closed: empty or invalid universe produces NO_TRADE.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from backend.data.collectors.base import (
    CollectorName,
    CollectorStatus,
    NormalizedCollectorResult,
)
from backend.data.universe_models import (
    UniverseMember,
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
    UniverseSnapshot,
)

KST = ZoneInfo("Asia/Seoul")


class UniverseSelectionResult(BaseModel):
    """Result of universe selection including lineage and fail-closed signal."""

    snapshot: UniverseSnapshot | None = None
    signal: str = "VALID"  # 'VALID' or 'NO_TRADE'
    reason: str | None = None
    included_symbols: list[str] = Field(default_factory=list)
    excluded_symbols: list[str] = Field(default_factory=list)
    lineage: dict[str, str] = Field(default_factory=dict)


class UniverseSelector:
    """Fixture-driven universe selector.

    Reads NormalizedCollectorResult objects (from P5A fixture collectors) and
    produces a UniverseSnapshot with tradable tickers, sectors, and metadata.
    No network calls are made. The output carries lineage fingerprints from
    the collector stage.

    Fail-closed: If the collector results are unusable or the resulting universe
    is empty/invalid, the result signal is 'NO_TRADE'.
    """

    def __init__(self, policy: UniversePolicy | None = None) -> None:
        self.policy = policy or UniversePolicy()

    def select(
        self,
        *,
        listed_stocks: NormalizedCollectorResult,
        daily_prices: NormalizedCollectorResult,
        disclosures: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        as_of_date: date,
        now: datetime | None = None,
    ) -> UniverseSelectionResult:
        """Select the tradable universe from collector fixture outputs.

        Args:
            listed_stocks: NormalizedCollectorResult from KRX listed-stock collector.
            daily_prices: NormalizedCollectorResult from KRX daily-price collector.
            disclosures: NormalizedCollectorResult from DART disclosure collector.
            financials: NormalizedCollectorResult from DART financial-statement collector.
            as_of_date: The target trading date.
            now: Optional override for the current timestamp (KST).

        Returns:
            UniverseSelectionResult with snapshot, signal, and lineage.
        """
        created_at = (now or datetime.now(KST)).astimezone(KST)

        # Validate collector results are usable
        inputs = {
            CollectorName.KRX_LISTED: listed_stocks,
            CollectorName.KRX_DAILY: daily_prices,
            CollectorName.DART_DISCLOSURES: disclosures,
            CollectorName.DART_FINANCIALS: financials,
        }

        errors = self._validate_inputs(inputs)
        if errors:
            return UniverseSelectionResult(
                snapshot=None,
                signal="NO_TRADE",
                reason=f"Collector results unusable: {'; '.join(errors)}",
                lineage=self._build_lineage(inputs),
            )

        # Build universe members from collector records
        members = self._build_members(
            listed_stocks=listed_stocks,
            daily_prices=daily_prices,
            disclosures=disclosures,
            financials=financials,
            as_of_date=as_of_date,
        )

        # Validate universe tickers are subset of collector output
        collector_symbols = self._collector_symbols(inputs)
        member_symbols = {m.symbol for m in members}
        non_collector_symbols = member_symbols - collector_symbols
        if non_collector_symbols:
            return UniverseSelectionResult(
                snapshot=None,
                signal="NO_TRADE",
                reason=(
                    f"Universe tickers not subset of collector output: "
                    f"{sorted(non_collector_symbols)}"
                ),
                lineage=self._build_lineage(inputs),
            )

        # Determine included/excluded
        included = [m for m in members if m.included]
        excluded = [m for m in members if not m.included]

        if not included:
            return UniverseSelectionResult(
                snapshot=None,
                signal="NO_TRADE",
                reason="Empty universe: no symbols passed inclusion criteria",
                included_symbols=[],
                excluded_symbols=[m.symbol for m in excluded],
                lineage=self._build_lineage(inputs),
            )

        # Build the UniverseSnapshot via UniverseBuilder to get proper lineage
        from backend.data.universe_builder import UniverseBuilder

        builder = UniverseBuilder(policy=self.policy)
        snapshot = builder.build(
            listed_stocks=listed_stocks,
            daily_prices=daily_prices,
            disclosures=disclosures,
            financials=financials,
            as_of_date=as_of_date,
            now=created_at,
        )

        # If builder produced FAIL status, return NO_TRADE
        if snapshot.quality_status is UniverseQualityStatus.FAIL:
            return UniverseSelectionResult(
                snapshot=snapshot,
                signal="NO_TRADE",
                reason="Universe quality status is FAIL",
                included_symbols=snapshot.included_symbols,
                excluded_symbols=snapshot.excluded_symbols,
                lineage=self._build_lineage(inputs),
            )

        return UniverseSelectionResult(
            snapshot=snapshot,
            signal="VALID",
            reason="Universe selection completed",
            included_symbols=snapshot.included_symbols,
            excluded_symbols=snapshot.excluded_symbols,
            lineage=self._build_lineage(inputs),
        )

    def _validate_inputs(
        self,
        inputs: dict[CollectorName, NormalizedCollectorResult],
    ) -> list[str]:
        """Validate that all collector results are usable."""
        errors: list[str] = []
        for expected_name, result in inputs.items():
            if result.collector_name is not expected_name:
                errors.append(f"{expected_name.value}: collector_name mismatch")
            if result.status is not CollectorStatus.PASS:
                errors.append(f"{expected_name.value}: status not PASS")
            if result.is_stale:
                errors.append(f"{expected_name.value}: stale data")
            if result.errors:
                errors.append(f"{expected_name.value}: errors present")
            if not result.records:
                if expected_name == CollectorName.DART_FINANCIALS and not self.policy.require_financials:
                    continue
                errors.append(f"{expected_name.value}: no records")
        return errors

    def _build_members(
        self,
        *,
        listed_stocks: NormalizedCollectorResult,
        daily_prices: NormalizedCollectorResult,
        disclosures: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        as_of_date: date,
    ) -> list[UniverseMember]:
        """Build universe members from collector records."""
        from collections import defaultdict

        price_map: dict[str, dict[str, Any]] = {}
        for record in daily_prices.records:
            symbol = str(record.get("symbol", ""))
            if symbol:
                price_map[symbol] = record

        financial_map: dict[str, dict[str, Any]] = {}
        for record in financials.records:
            symbol = str(record.get("symbol", ""))
            if symbol:
                financial_map[symbol] = record

        disclosure_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in disclosures.records:
            symbol = record.get("symbol")
            if symbol:
                disclosure_map[str(symbol)].append(record)

        members: list[UniverseMember] = []
        for listed in listed_stocks.records:
            symbol = str(listed.get("symbol", ""))
            if not symbol:
                continue

            reasons = self._member_reasons(
                listed,
                price=price_map.get(symbol),
                financial=financial_map.get(symbol),
                disclosures=disclosure_map.get(symbol, []),
                as_of_date=as_of_date,
            )

            risk_tags = sorted(
                {
                    str(tag).upper()
                    for disclosure in disclosure_map.get(symbol, [])
                    for tag in disclosure.get("risk_tags", [])
                }
            )

            financial_complete = bool(
                financial_map.get(symbol) is not None
                and all(
                    financial_map[symbol].get(field_name) is not None
                    for field_name in self.policy.required_financial_fields
                )
            )

            price = price_map.get(symbol)
            close_price = None
            trading_value = None
            trade_date = None
            if price:
                if price.get("close_price") is not None:
                    close_price = Decimal(str(price["close_price"]))
                if price.get("trading_value") is not None:
                    trading_value = Decimal(str(price["trading_value"]))
                td = price.get("trade_date")
                if td is not None:
                    if isinstance(td, date) and not isinstance(td, datetime):
                        trade_date = td
                    else:
                        trade_date = date.fromisoformat(str(td))

            members.append(
                UniverseMember(
                    symbol=symbol,
                    name=str(listed.get("name", "")),
                    market=str(listed.get("market", "")),
                    included=not reasons,
                    quality_status=(
                        UniverseQualityStatus.PASS
                        if not reasons
                        else UniverseQualityStatus.FAIL
                    ),
                    reason_codes=reasons,
                    exclusion_reasons=[
                        _REASON_DESCRIPTIONS.get(code, code.value)
                        for code in reasons
                    ],
                    trade_date=trade_date,
                    close_price=close_price,
                    trading_value=trading_value,
                    risk_tags=risk_tags,
                    financial_complete=financial_complete,
                )
            )

        return members

    def _member_reasons(
        self,
        listed: dict[str, Any],
        *,
        price: dict[str, Any] | None,
        financial: dict[str, Any] | None,
        disclosures: list[dict[str, Any]],
        as_of_date: date,
    ) -> list[UniverseReasonCode]:
        """Determine exclusion reasons for a member."""
        reasons: list[UniverseReasonCode] = []

        if not bool(listed.get("is_active")):
            reasons.append(UniverseReasonCode.LISTING_INACTIVE)

        delisting_date = _as_date(listed.get("delisting_date"))
        if delisting_date is not None and delisting_date <= as_of_date:
            reasons.append(UniverseReasonCode.DELISTED)

        if listed.get("is_trading_suspended") is True:
            reasons.append(UniverseReasonCode.TRADING_SUSPENDED)

        if listed.get("is_management_issue") is True:
            reasons.append(UniverseReasonCode.MANAGEMENT_ISSUE)

        if price is None:
            reasons.append(UniverseReasonCode.DAILY_PRICE_MISSING)
        else:
            if any(
                price.get(field_name) is None
                for field_name in (
                    "open_price",
                    "high_price",
                    "low_price",
                    "close_price",
                    "volume",
                )
            ):
                reasons.append(UniverseReasonCode.REQUIRED_PRICE_FIELDS_MISSING)

            trade_date = _as_date(price.get("trade_date"))
            if trade_date != as_of_date or price.get("quality_status") != "PASS":
                reasons.append(UniverseReasonCode.PRICE_DATA_STALE)

            trading_value = price.get("trading_value")
            if trading_value is None:
                reasons.append(UniverseReasonCode.TRADING_VALUE_MISSING)
            elif Decimal(str(trading_value)) < self.policy.minimum_trading_value:
                reasons.append(UniverseReasonCode.TRADING_VALUE_BELOW_MINIMUM)

        risk_tags = {
            str(tag).upper()
            for disclosure in disclosures
            for tag in disclosure.get("risk_tags", [])
        }
        if risk_tags.intersection(self.policy.blocked_risk_tags):
            reasons.append(UniverseReasonCode.DISCLOSURE_RISK_BLOCKED)

        if self.policy.require_financials:
            if financial is None:
                reasons.append(UniverseReasonCode.FINANCIAL_DATA_MISSING)
            elif any(
                financial.get(field_name) is None
                for field_name in self.policy.required_financial_fields
            ):
                reasons.append(UniverseReasonCode.FINANCIAL_DATA_INCOMPLETE)

        return sorted(set(reasons), key=lambda item: item.value)

    @staticmethod
    def _collector_symbols(
        inputs: dict[CollectorName, NormalizedCollectorResult],
    ) -> set[str]:
        """Extract all symbols from collector outputs."""
        symbols: set[str] = set()
        for result in inputs.values():
            for record in result.records:
                symbol = record.get("symbol")
                if symbol:
                    symbols.add(str(symbol))
        return symbols

    @staticmethod
    def _build_lineage(
        inputs: dict[CollectorName, NormalizedCollectorResult],
    ) -> dict[str, str]:
        """Build lineage fingerprints from collector outputs."""
        return {
            name.value: result.output_fingerprint
            for name, result in inputs.items()
        }


def _as_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value))


_REASON_DESCRIPTIONS: dict[UniverseReasonCode, str] = {
    UniverseReasonCode.COLLECTOR_RESULT_UNUSABLE: "Required collector result is not usable",
    UniverseReasonCode.LISTING_INACTIVE: "Listed-stock record is inactive",
    UniverseReasonCode.DELISTED: "Stock is delisted as of the snapshot date",
    UniverseReasonCode.TRADING_SUSPENDED: "Stock is trading-suspended",
    UniverseReasonCode.MANAGEMENT_ISSUE: "Stock is designated as a management issue",
    UniverseReasonCode.DAILY_PRICE_MISSING: "Required daily price is missing",
    UniverseReasonCode.REQUIRED_PRICE_FIELDS_MISSING: "Required OHLCV field is missing",
    UniverseReasonCode.PRICE_DATA_STALE: "Daily price does not match the snapshot date",
    UniverseReasonCode.TRADING_VALUE_MISSING: "Required trading value is missing",
    UniverseReasonCode.TRADING_VALUE_BELOW_MINIMUM: "Trading value is below policy minimum",
    UniverseReasonCode.DISCLOSURE_RISK_BLOCKED: "Blocking disclosure risk tag is present",
    UniverseReasonCode.FINANCIAL_DATA_MISSING: "Financial statement record is missing",
    UniverseReasonCode.FINANCIAL_DATA_INCOMPLETE: "Required financial fields are incomplete",
    UniverseReasonCode.DUPLICATE_SYMBOL_DATA: "Collector supplied duplicate symbol records",
}
