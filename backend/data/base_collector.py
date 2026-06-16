import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from backend.config import get_settings
from backend.logging_utils import get_logger, mask_string

logger = get_logger(__name__)


class AsyncHttpClient(Protocol):
    async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        ...


@dataclass(frozen=True)
class CollectorAuditEvent:
    code: str
    message: str
    scope: str = "global"
    symbol: str | None = None
    severity: str = "WARNING"


@dataclass(frozen=True)
class HttpFetchResult:
    ok: bool
    url: str
    method: str
    attempts: int
    status_code: int | None = None
    payload: Any | None = None
    error_code: str | None = None
    audit_events: tuple[CollectorAuditEvent, ...] = field(default_factory=tuple)


class BaseCollector:
    """Safe common HTTP boundary for idempotent market-data collectors."""

    def __init__(
        self,
        *,
        collector_name: str,
        collector_version: str,
        client: AsyncHttpClient | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        base_delay_seconds: float = 0.25,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        settings = get_settings()
        self.collector_name = collector_name
        self.collector_version = collector_version
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else settings.COLLECTOR_TIMEOUT_SECONDS
        )
        self.max_retries = (
            max_retries if max_retries is not None else settings.COLLECTOR_MAX_RETRIES
        )
        self.base_delay_seconds = base_delay_seconds
        self._owned_client = client is None
        self.client = client or httpx.AsyncClient(timeout=self.timeout_seconds)
        self._sleep = sleep

    async def close(self) -> None:
        if self._owned_client and isinstance(self.client, httpx.AsyncClient):
            await self.client.aclose()

    async def fetch_json_get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> HttpFetchResult:
        return await self.fetch_json("GET", url, params=params)

    async def fetch_json(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Mapping[str, Any] | None = None,
    ) -> HttpFetchResult:
        method = method.upper()
        retries = self.max_retries if method == "GET" else 0

        for attempt_index in range(retries + 1):
            attempts = attempt_index + 1
            try:
                response = await self.client.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    timeout=self.timeout_seconds,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt_index < retries:
                    await self._backoff(attempt_index)
                    continue
                return self._failure(
                    url=url,
                    method=method,
                    attempts=attempts,
                    error_code="HTTP_TRANSPORT_ERROR",
                    message=mask_string(str(exc)),
                )

            if response.status_code >= 400:
                if attempt_index < retries and self._retryable_status(response.status_code):
                    await self._backoff(attempt_index)
                    continue
                return self._failure(
                    url=url,
                    method=method,
                    attempts=attempts,
                    status_code=response.status_code,
                    error_code="HTTP_STATUS_ERROR",
                    message=f"HTTP status {response.status_code}",
                )

            try:
                payload = response.json()
            except ValueError:
                return self._failure(
                    url=url,
                    method=method,
                    attempts=attempts,
                    status_code=response.status_code,
                    error_code="JSON_PARSE_FAILED",
                    message="Collector response body was not valid JSON; raw body was not stored.",
                )

            return HttpFetchResult(
                ok=True,
                url=url,
                method=method,
                attempts=attempts,
                status_code=response.status_code,
                payload=payload,
            )

        raise RuntimeError("unreachable collector retry loop")

    async def _backoff(self, attempt_index: int) -> None:
        await self._sleep(self.base_delay_seconds * (2**attempt_index))

    @staticmethod
    def _retryable_status(status_code: int) -> bool:
        return status_code == 429 or 500 <= status_code < 600

    @staticmethod
    def _failure(
        *,
        url: str,
        method: str,
        attempts: int,
        error_code: str,
        message: str,
        status_code: int | None = None,
    ) -> HttpFetchResult:
        event = CollectorAuditEvent(code=error_code, message=message)
        logger.warning("%s collector failure: %s", method, message)
        return HttpFetchResult(
            ok=False,
            url=url,
            method=method,
            attempts=attempts,
            status_code=status_code,
            error_code=error_code,
            audit_events=(event,),
        )
