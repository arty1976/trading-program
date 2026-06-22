"""Secret-safe deterministic fixture replay for P5A collectors."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from backend.data.collector_manifest import CollectorRunManifest, assert_secret_free
from backend.data.collectors.base import (
    SUPPORTED_SCHEMA_VERSION,
    CollectorMode,
    CollectorName,
    CollectorSchemaError,
    CollectorStatus,
    NormalizedCollectorResult,
    RateLimitState,
)
from backend.data.schemas.market_data import (
    DailyPriceRecord,
    DartDisclosureRecord,
    FinancialStatementRecord,
    ListedStockRecord,
)


KST = ZoneInfo("Asia/Seoul")
_MODELS = {
    CollectorName.KRX_LISTED: ListedStockRecord,
    CollectorName.KRX_DAILY: DailyPriceRecord,
    CollectorName.DART_DISCLOSURES: DartDisclosureRecord,
    CollectorName.DART_FINANCIALS: FinancialStatementRecord,
}


def load_fixture(path: str | Path) -> dict[str, Any]:
    fixture_path = Path(path).expanduser().resolve()
    try:
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CollectorSchemaError("Collector fixture is missing or invalid JSON") from exc
    if not isinstance(payload, dict):
        raise CollectorSchemaError("Collector fixture root must be an object")
    try:
        assert_secret_free(payload)
    except ValueError as exc:
        raise CollectorSchemaError("Collector fixture contains a sensitive field") from exc
    return payload


def validate_fixture_schema(
    collector_name: CollectorName | str,
    payload: dict[str, Any],
) -> None:
    name = CollectorName(collector_name)
    if payload.get("schema_version") != SUPPORTED_SCHEMA_VERSION:
        raise CollectorSchemaError("Unsupported collector fixture schema version")
    if payload.get("collector_name") != name.value:
        raise CollectorSchemaError("Collector fixture name does not match request")
    if not isinstance(payload.get("source"), str) or not payload["source"].strip():
        raise CollectorSchemaError("Collector fixture source is required")
    if not isinstance(payload.get("records"), list):
        raise CollectorSchemaError("Collector fixture records must be a list")
    try:
        collected_at = datetime.fromisoformat(str(payload.get("collected_at")))
    except (TypeError, ValueError) as exc:
        raise CollectorSchemaError("Collector fixture collected_at is invalid") from exc
    if collected_at.tzinfo is None or collected_at.utcoffset() is None:
        raise CollectorSchemaError("Collector fixture collected_at must be timezone-aware")


def replay_collector_fixture(
    collector_name: CollectorName | str,
    fixture_path: str | Path,
    *,
    mode: CollectorMode = CollectorMode.FIXTURE,
    target_date: date | None = None,
    symbol: str | None = None,
    now: datetime | None = None,
) -> NormalizedCollectorResult:
    name = CollectorName(collector_name)
    path = Path(fixture_path).expanduser().resolve()
    payload = load_fixture(path)
    validate_fixture_schema(name, payload)
    input_fingerprint = _fingerprint(payload)
    collected_at = datetime.fromisoformat(str(payload["collected_at"])).astimezone(KST)
    model_type = _MODELS[name]
    normalized: list[dict[str, Any]] = []
    stale = False

    for raw_record in payload["records"]:
        if not isinstance(raw_record, dict):
            raise CollectorSchemaError("Collector fixture record must be an object")
        record_data = dict(raw_record)
        record_data.setdefault("source", payload["source"])
        record_data.setdefault("collected_at", collected_at)
        if name is CollectorName.DART_DISCLOSURES:
            record_data["risk_tags"] = _disclosure_risk_tags(record_data)
        try:
            record = model_type.model_validate(record_data)
        except ValidationError as exc:
            raise CollectorSchemaError(
                f"Collector fixture record failed schema validation: {exc.error_count()} error(s)"
            ) from exc
        if (
            symbol is not None
            and getattr(record, "symbol", None) != _normalize_filter_symbol(symbol)
        ):
            continue
        record_payload = record.model_dump(mode="json")
        if (
            name is CollectorName.KRX_DAILY
            and target_date is not None
            and record.trade_date != target_date
        ):
            stale = True
            record_payload["quality_status"] = "WARN"
        normalized.append(record_payload)

    warnings = ["STALE_TRADE_DATE"] if stale else []
    status = CollectorStatus.WARN if stale else CollectorStatus.PASS
    output_fingerprint = _fingerprint(normalized)
    completed_at = (now or datetime.now(KST)).astimezone(KST)
    manifest = CollectorRunManifest(
        run_id=f"COL-{uuid4().hex}",
        collector_name=name.value,
        mode=CollectorMode(mode).value,
        started_at=completed_at,
        completed_at=completed_at,
        status=status.value,
        record_count=len(normalized),
        warning_count=len(warnings),
        error_count=0,
        input_fingerprint=input_fingerprint,
        output_fingerprint=output_fingerprint,
        fixture_path=str(path),
        real_smoke_confirmed=False,
        source_version=(
            str(payload["source_version"])
            if payload.get("source_version") is not None
            else None
        ),
        notes="P5A fixture replay; no external network",
    )
    return NormalizedCollectorResult(
        collector_name=name,
        mode=CollectorMode(mode),
        status=status,
        source=payload["source"],
        collected_at=collected_at,
        records=normalized,
        warnings=warnings,
        errors=[],
        schema_version=SUPPORTED_SCHEMA_VERSION,
        input_fingerprint=input_fingerprint,
        output_fingerprint=output_fingerprint,
        rate_limit_state=RateLimitState(),
        manifest=manifest,
        is_stale=stale,
        network_calls=0,
    )


def _disclosure_risk_tags(record: dict[str, Any]) -> list[str]:
    explicit = record.get("risk_tags")
    if isinstance(explicit, list) and explicit:
        return [str(item) for item in explicit]
    report_name = str(record.get("report_name", "")).lower()
    mappings = {
        "유상증자": "CAPITAL_INCREASE",
        "감자": "CAPITAL_REDUCTION",
        "회생": "RESTRUCTURING",
        "상장폐지": "DELISTING_RISK",
        "불성실": "DISCLOSURE_VIOLATION",
        "bankruptcy": "BANKRUPTCY",
    }
    return [tag for keyword, tag in mappings.items() if keyword in report_name]


def _normalize_filter_symbol(symbol: str) -> str:
    text = str(symbol).strip()
    return text.zfill(6) if text.isdigit() and len(text) <= 6 else text


def _fingerprint(value: Any) -> str:
    canonical = json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
