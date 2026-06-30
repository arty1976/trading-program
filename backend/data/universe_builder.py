"""Fixture-first P5B Universe Builder over P5A normalized collector results."""

from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from backend.data.collectors.base import (
    SUPPORTED_SCHEMA_VERSION,
    CollectorName,
    CollectorStatus,
    NormalizedCollectorResult,
)
from backend.data.universe_models import (
    REASON_DESCRIPTIONS,
    UniverseBuildManifest,
    UniverseMember,
    UniversePolicy,
    UniverseQualityStatus,
    UniverseReasonCode,
    UniverseSnapshot,
)
from backend.deterministic_ids import deterministic_evidence_id


KST = ZoneInfo("Asia/Seoul")


class UniverseBuilder:
    def __init__(self, policy: UniversePolicy | None = None) -> None:
        self.policy = policy or UniversePolicy()

    def build(
        self,
        *,
        listed_stocks: NormalizedCollectorResult,
        daily_prices: NormalizedCollectorResult,
        disclosures: NormalizedCollectorResult,
        financials: NormalizedCollectorResult,
        as_of_date: date,
        now: datetime | None = None,
    ) -> UniverseSnapshot:
        inputs = {
            CollectorName.KRX_LISTED: listed_stocks,
            CollectorName.KRX_DAILY: daily_prices,
            CollectorName.DART_DISCLOSURES: disclosures,
            CollectorName.DART_FINANCIALS: financials,
        }
        global_errors = self._validate_inputs(inputs)
        global_warnings = sorted(
            {
                f"{name.value}:{warning}"
                for name, result in inputs.items()
                for warning in result.warnings
            }
        )
        price_map, price_duplicates = _index_by_symbol(daily_prices.records)
        financial_map, financial_duplicates = _index_by_symbol(financials.records)
        disclosure_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in disclosures.records:
            if record.get("symbol"):
                disclosure_map[str(record["symbol"])].append(record)

        duplicate_symbols = price_duplicates | financial_duplicates
        members: list[UniverseMember] = []
        seen_listed: set[str] = set()
        listed_duplicates: set[str] = set()
        for listed in listed_stocks.records:
            symbol = str(listed.get("symbol", ""))
            if symbol in seen_listed:
                listed_duplicates.add(symbol)
                continue
            seen_listed.add(symbol)
            reasons = self._member_reasons(
                listed,
                price=price_map.get(symbol),
                financial=financial_map.get(symbol),
                disclosures=disclosure_map.get(symbol, []),
                as_of_date=as_of_date,
            )
            if symbol in duplicate_symbols:
                reasons.append(UniverseReasonCode.DUPLICATE_SYMBOL_DATA)
            if global_errors:
                reasons.append(UniverseReasonCode.COLLECTOR_RESULT_UNUSABLE)
            members.append(
                self._member(
                    listed,
                    price=price_map.get(symbol),
                    financial=financial_map.get(symbol),
                    disclosures=disclosure_map.get(symbol, []),
                    reasons=reasons,
                )
            )

        if listed_duplicates:
            global_errors.append("DUPLICATE_LISTED_SYMBOL_DATA")
            for member in members:
                if member.symbol in listed_duplicates:
                    member.reason_codes = sorted(
                        set(member.reason_codes)
                        | {UniverseReasonCode.DUPLICATE_SYMBOL_DATA},
                        key=lambda item: item.value,
                    )
                    member.exclusion_reasons = [
                        REASON_DESCRIPTIONS[code] for code in member.reason_codes
                    ]
                    member.included = False
                    member.quality_status = UniverseQualityStatus.FAIL

        included_count = sum(member.included for member in members)
        if global_errors or included_count == 0:
            status = UniverseQualityStatus.FAIL
        elif global_warnings:
            status = UniverseQualityStatus.WARN
        else:
            status = UniverseQualityStatus.PASS
        if status is UniverseQualityStatus.FAIL:
            for member in members:
                if member.included:
                    member.included = False
                    member.quality_status = UniverseQualityStatus.FAIL
                    member.reason_codes = [
                        UniverseReasonCode.COLLECTOR_RESULT_UNUSABLE
                    ]
                    member.exclusion_reasons = [
                        REASON_DESCRIPTIONS[
                            UniverseReasonCode.COLLECTOR_RESULT_UNUSABLE
                        ]
                    ]
            included_count = 0

        created_at = (now or datetime.now(KST)).astimezone(KST)
        output_fingerprint = _output_fingerprint(
            as_of_date=as_of_date,
            members=members,
            policy=self.policy,
        )
        snapshot_id = deterministic_evidence_id(
            "UNI",
            as_of_date,
            {
                "output_fingerprint": output_fingerprint,
                "inputs": {
                    name.value: result.output_fingerprint
                    for name, result in inputs.items()
                },
            },
        )
        reason_counts = Counter(
            code.value for member in members for code in member.reason_codes
        )
        manifest = UniverseBuildManifest(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            created_at=created_at,
            status=status,
            input_fingerprints={
                name.value: result.output_fingerprint
                for name, result in inputs.items()
            },
            output_fingerprint=output_fingerprint,
            total_count=len(members),
            included_count=included_count,
            excluded_count=len(members) - included_count,
            reason_counts=dict(sorted(reason_counts.items())),
            policy=self.policy.model_dump(mode="json"),
            network_calls=sum(result.network_calls for result in inputs.values()),
        )
        return UniverseSnapshot(
            snapshot_id=snapshot_id,
            as_of_date=as_of_date,
            created_at=created_at,
            quality_status=status,
            members=sorted(members, key=lambda member: member.symbol),
            warnings=global_warnings,
            errors=sorted(set(global_errors)),
            output_fingerprint=output_fingerprint,
            manifest=manifest,
        )

    @staticmethod
    def _validate_inputs(
        inputs: dict[CollectorName, NormalizedCollectorResult],
    ) -> list[str]:
        errors: list[str] = []
        for expected_name, result in inputs.items():
            if result.collector_name is not expected_name:
                errors.append(f"COLLECTOR_NAME_MISMATCH:{expected_name.value}")
            if result.status is not CollectorStatus.PASS:
                errors.append(f"COLLECTOR_STATUS_NOT_PASS:{expected_name.value}")
            if result.is_stale:
                errors.append(f"COLLECTOR_STALE:{expected_name.value}")
            if result.schema_version != SUPPORTED_SCHEMA_VERSION:
                errors.append(f"COLLECTOR_SCHEMA_UNSUPPORTED:{expected_name.value}")
            if result.errors:
                errors.append(f"COLLECTOR_ERRORS_PRESENT:{expected_name.value}")
            if not result.records:
                errors.append(f"COLLECTOR_EMPTY:{expected_name.value}")
        return errors

    def _member_reasons(
        self,
        listed: dict[str, Any],
        *,
        price: dict[str, Any] | None,
        financial: dict[str, Any] | None,
        disclosures: list[dict[str, Any]],
        as_of_date: date,
    ) -> list[UniverseReasonCode]:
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

    def _member(
        self,
        listed: dict[str, Any],
        *,
        price: dict[str, Any] | None,
        financial: dict[str, Any] | None,
        disclosures: list[dict[str, Any]],
        reasons: list[UniverseReasonCode],
    ) -> UniverseMember:
        risk_tags = sorted(
            {
                str(tag).upper()
                for disclosure in disclosures
                for tag in disclosure.get("risk_tags", [])
            }
        )
        financial_complete = bool(
            financial is not None
            and all(
                financial.get(field_name) is not None
                for field_name in self.policy.required_financial_fields
            )
        )
        return UniverseMember(
            symbol=str(listed["symbol"]),
            name=str(listed["name"]),
            market=str(listed["market"]),
            included=not reasons,
            quality_status=(
                UniverseQualityStatus.PASS
                if not reasons
                else UniverseQualityStatus.FAIL
            ),
            reason_codes=reasons,
            exclusion_reasons=[REASON_DESCRIPTIONS[code] for code in reasons],
            trade_date=_as_date(price.get("trade_date")) if price else None,
            close_price=(
                Decimal(str(price["close_price"]))
                if price and price.get("close_price") is not None
                else None
            ),
            trading_value=(
                Decimal(str(price["trading_value"]))
                if price and price.get("trading_value") is not None
                else None
            ),
            risk_tags=risk_tags,
            financial_complete=financial_complete,
        )


def _index_by_symbol(
    records: list[dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    indexed: dict[str, dict[str, Any]] = {}
    duplicates: set[str] = set()
    for record in records:
        symbol = record.get("symbol")
        if not symbol:
            continue
        symbol = str(symbol)
        if symbol in indexed:
            duplicates.add(symbol)
        else:
            indexed[symbol] = record
    return indexed, duplicates


def _as_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    return date.fromisoformat(str(value))


def _output_fingerprint(
    *,
    as_of_date: date,
    members: list[UniverseMember],
    policy: UniversePolicy,
) -> str:
    payload = {
        "schema_version": "p5b.v1",
        "as_of_date": as_of_date.isoformat(),
        "members": [
            member.model_dump(mode="json")
            for member in sorted(members, key=lambda item: item.symbol)
        ],
        "policy": policy.model_dump(mode="json"),
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
