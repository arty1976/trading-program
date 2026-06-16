from datetime import date, datetime
from zoneinfo import ZoneInfo

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from backend.data import (
    BaseCollector,
    CollectionManifestRecord,
    DartCollector,
    KRX_EOD_ALLOWLIST,
    ManifestStatus,
    PayloadRejected,
    RawIngestionService,
    RawPayloadInput,
    requested_universe_hash,
    sanitize_payload,
)
from backend.db.base import Base
import backend.db.models  # noqa: F401
from backend.db.models.market import MarketRawData
from backend.db.repositories import ManifestRepository


KST = ZoneInfo("Asia/Seoul")


class FakeHttpClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
        self.methods = []

    async def request(self, method, url, **kwargs):
        self.calls += 1
        self.methods.append(method)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest_asyncio.fixture
async def session_factory():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    yield factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_get_requests_retry_with_backoff_but_post_does_not_retry():
    slept = []

    async def fake_sleep(delay):
        slept.append(delay)

    get_client = FakeHttpClient(
        [
            httpx.Response(500, json={"error": "temporary"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    collector = BaseCollector(
        collector_name="test",
        collector_version="v1",
        client=get_client,
        max_retries=2,
        sleep=fake_sleep,
    )

    result = await collector.fetch_json_get("https://example.test/krx")

    assert result.ok is True
    assert result.attempts == 2
    assert slept == [0.25]

    post_client = FakeHttpClient(
        [
            httpx.Response(500, json={"error": "temporary"}),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    collector = BaseCollector(
        collector_name="test",
        collector_version="v1",
        client=post_client,
        max_retries=2,
        sleep=fake_sleep,
    )

    result = await collector.fetch_json("POST", "https://example.test/submit")

    assert result.ok is False
    assert result.attempts == 1
    assert post_client.calls == 1


@pytest.mark.asyncio
async def test_json_parse_failure_returns_no_payload_or_raw_body():
    client = FakeHttpClient(
        [httpx.Response(200, content=b'not-json-with-token="secret-value"')]
    )
    collector = BaseCollector(
        collector_name="test",
        collector_version="v1",
        client=client,
        max_retries=0,
    )

    result = await collector.fetch_json_get("https://example.test/bad-json")

    assert result.ok is False
    assert result.error_code == "JSON_PARSE_FAILED"
    assert result.payload is None
    assert "secret-value" not in result.audit_events[0].message


def test_manifest_hash_and_dart_zero_rows_success_contract():
    started_at = datetime(2026, 6, 16, 8, 0, tzinfo=KST)
    base = {
        "source": "dart",
        "target_date": date(2026, 6, 16),
        "snapshot_id": "dart-1",
        "requested_universe_hash": requested_universe_hash(["005930", "000660"]),
        "requested_symbol_count": 2,
        "covered_symbol_count": 2,
        "http_success": True,
        "complete_pages_fetched": True,
        "collector_name": "dart_collector",
        "collector_version": "p2-03",
        "started_at": started_at,
        "completed_at": started_at,
        "status": ManifestStatus.SUCCESS,
    }

    assert requested_universe_hash(["000660", "005930"]) == base["requested_universe_hash"]
    assert DartCollector.zero_rows_are_success(CollectionManifestRecord(**base)) is True

    incomplete = dict(base, complete_pages_fetched=False)
    assert DartCollector.zero_rows_are_success(CollectionManifestRecord(**incomplete)) is False


def test_payload_sanitization_filters_headers_allowlist_and_stable_hash():
    payload_a = {
        "headers": {"Authorization": "Bearer should-not-be-stored"},
        "symbol": "005930",
        "trade_date": date(2026, 6, 16),
        "close_price": "70000",
        "ignored_field": "drop-me",
    }
    payload_b = {
        "ignored_field": "drop-me",
        "close_price": "70000",
        "trade_date": date(2026, 6, 16),
        "symbol": "005930",
        "headers": {"Authorization": "Bearer should-not-be-stored"},
    }

    sanitized_a = sanitize_payload(payload_a, allowlist=KRX_EOD_ALLOWLIST)
    sanitized_b = sanitize_payload(payload_b, allowlist=KRX_EOD_ALLOWLIST)

    assert sanitized_a.payload_hash == sanitized_b.payload_hash
    assert "headers" not in sanitized_a.data
    assert "ignored_field" not in sanitized_a.data
    assert sanitized_a.data["symbol"] == "005930"


def test_payload_sanitization_rejects_sensitive_payloads():
    with pytest.raises(PayloadRejected, match="sensitive payload key"):
        sanitize_payload(
            {
                "symbol": "005930",
                "trade_date": "2026-06-16",
                "close_price": "70000",
                "account_no": "12345678-01",
            },
            allowlist=KRX_EOD_ALLOWLIST | {"account_no"},
        )


@pytest.mark.asyncio
async def test_raw_ingestion_excludes_bad_symbol_and_stores_sanitized_payload(session_factory):
    async with session_factory() as session:
        manifest_repo = ManifestRepository(session)
        manifest = await manifest_repo.upsert_manifest(
            source="krx",
            target_date=date(2026, 6, 16),
            snapshot_id="krx-1",
            started_at=datetime(2026, 6, 16, 8, 0, tzinfo=KST),
            status="RUNNING",
        )
        service = RawIngestionService(manifest_repo)

        result = await service.ingest(
            [
                RawPayloadInput(
                    manifest_id=manifest.id,
                    symbol="005930",
                    trade_date=date(2026, 6, 16),
                    source="krx",
                    observed_at=datetime(2026, 6, 16, 8, 1, tzinfo=KST),
                    payload={
                        "symbol": "005930",
                        "trade_date": "2026-06-16",
                        "close_price": "70000",
                        "headers": {"Authorization": "Bearer no-store"},
                    },
                ),
                RawPayloadInput(
                    manifest_id=manifest.id,
                    symbol="000660",
                    trade_date=date(2026, 6, 16),
                    source="krx",
                    observed_at=datetime(2026, 6, 16, 8, 1, tzinfo=KST),
                    payload={
                        "symbol": "000660",
                        "trade_date": "2026-06-16",
                        "close_price": "120000",
                        "token": "reject-me",
                    },
                ),
            ],
            allowlist=KRX_EOD_ALLOWLIST,
        )
        await session.commit()

        assert result.saved_count == 1
        assert result.excluded_symbols == ("000660",)
        assert result.audit_events[0].code == "PAYLOAD_REJECTED"

        row = (await session.execute(select(MarketRawData))).scalar_one()
        assert row.symbol == "005930"
        assert "payload_hash" in row.payload
        assert "headers" not in row.payload["data"]
        assert "token" not in str(row.payload)
