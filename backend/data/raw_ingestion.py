import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from backend.data.base_collector import CollectorAuditEvent
from backend.db.repositories import ManifestRepository
from backend.logging_utils import mask_string


HEADER_KEYS = {"headers", "http_headers", "request_headers", "response_headers"}
SENSITIVE_KEYS = {
    "authorization",
    "cookie",
    "set-cookie",
    "token",
    "access_token",
    "refresh_token",
    "app_key",
    "app_secret",
    "api_key",
    "apikey",
    "secret",
    "password",
    "account",
    "account_no",
    "account_number",
    "account_password",
    "kis_app_key",
    "kis_app_secret",
    "cano",
}


class PayloadRejected(ValueError):
    pass


@dataclass(frozen=True)
class RawPayloadInput:
    manifest_id: int
    symbol: str
    trade_date: date
    source: str
    payload: Mapping[str, Any]
    observed_at: datetime


@dataclass(frozen=True)
class SanitizedPayload:
    data: dict[str, Any]
    payload_hash: str


@dataclass(frozen=True)
class RawIngestionResult:
    saved_count: int
    excluded_symbols: tuple[str, ...] = field(default_factory=tuple)
    audit_events: tuple[CollectorAuditEvent, ...] = field(default_factory=tuple)


def sanitize_payload(
    payload: Mapping[str, Any],
    *,
    allowlist: set[str] | frozenset[str],
) -> SanitizedPayload:
    scrubbed = _drop_headers(dict(payload))
    sensitive_path = _find_sensitive_key(scrubbed)
    if sensitive_path is not None:
        raise PayloadRejected(f"sensitive payload key rejected at {sensitive_path}")

    filtered = {key: scrubbed[key] for key in sorted(allowlist) if key in scrubbed}
    if not filtered:
        raise PayloadRejected("payload did not contain any allowed fields")

    normalized = _normalize_json(filtered)
    canonical = json.dumps(
        normalized,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    masked_canonical = mask_string(canonical)
    payload_hash = hashlib.sha256(masked_canonical.encode("utf-8")).hexdigest()
    return SanitizedPayload(data=normalized, payload_hash=payload_hash)


class RawIngestionService:
    def __init__(self, manifest_repository: ManifestRepository) -> None:
        self.manifest_repository = manifest_repository

    async def ingest(
        self,
        rows: Sequence[RawPayloadInput],
        *,
        allowlist: set[str] | frozenset[str],
    ) -> RawIngestionResult:
        prepared_rows: list[dict[str, Any]] = []
        excluded_symbols: list[str] = []
        audit_events: list[CollectorAuditEvent] = []

        for row in rows:
            try:
                sanitized = sanitize_payload(row.payload, allowlist=allowlist)
            except PayloadRejected as exc:
                excluded_symbols.append(row.symbol)
                audit_events.append(
                    CollectorAuditEvent(
                        code="PAYLOAD_REJECTED",
                        message=str(exc),
                        scope="symbol",
                        symbol=row.symbol,
                    )
                )
                continue

            prepared_rows.append(
                {
                    "manifest_id": row.manifest_id,
                    "symbol": row.symbol,
                    "trade_date": row.trade_date,
                    "source": row.source,
                    "payload": {
                        "payload_hash": sanitized.payload_hash,
                        "data": sanitized.data,
                    },
                    "observed_at": row.observed_at,
                }
            )

        saved_count = await self.manifest_repository.save_raw_payloads(prepared_rows)
        return RawIngestionResult(
            saved_count=saved_count,
            excluded_symbols=tuple(excluded_symbols),
            audit_events=tuple(audit_events),
        )


def _drop_headers(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {
            key: _drop_headers(item)
            for key, item in value.items()
            if str(key).lower() not in HEADER_KEYS
        }
    if isinstance(value, list):
        return [_drop_headers(item) for item in value]
    return value


def _find_sensitive_key(value: Any, path: str = "$") -> str | None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            key_text = str(key).lower()
            current_path = f"{path}.{key}"
            if key_text in SENSITIVE_KEYS:
                return current_path
            found = _find_sensitive_key(item, current_path)
            if found is not None:
                return found
    elif isinstance(value, list):
        for index, item in enumerate(value):
            found = _find_sensitive_key(item, f"{path}[{index}]")
            if found is not None:
                return found
    return None


def _normalize_json(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {str(key): _normalize_json(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_normalize_json(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
