"""Async OpenRouter/Qwen decision worker with deterministic fallback handling."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Literal, Protocol
from zoneinfo import ZoneInfo

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.ai.fallback import (
    FallbackDecision,
    FallbackInput,
    FallbackRuleEngine,
    TradeAction,
)
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings, get_settings
from backend.logging_utils import get_logger
from backend.security.masking import mask_string
from backend.trading.pipeline_context import TradingPipelineContext

logger = get_logger(__name__)
KST = ZoneInfo("Asia/Seoul")

QwenWorkerStatus = Literal["SUCCESS", "FALLBACK", "FAIL"]
QwenDecisionSource = Literal["openrouter", "fallback"]
ResponseFormatMode = Literal["json_schema", "json_object"]
NowProvider = Callable[[], datetime]
SleepFn = Callable[[float], Awaitable[None]]

RETRYABLE_HTTP_STATUSES = {408, 429, 500, 502, 503, 524, 529}
SCHEMA_FALLBACK_STATUSES = {400, 422}


class AsyncQwenHttpClient(Protocol):
    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        ...


class QwenDecisionWorkerResult(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    status: QwenWorkerStatus
    source: QwenDecisionSource
    raw_decision: dict[str, Any] | str | None = None
    fallback_decision: FallbackDecision | None = None
    reason: str | None = None
    error_code: str | None = None
    warnings: list[str] = Field(default_factory=list)
    attempts: int = Field(default=0, ge=0)
    response_format: ResponseFormatMode | None = None

    @model_validator(mode="after")
    def validate_contract(self) -> "QwenDecisionWorkerResult":
        if self.status == "SUCCESS":
            if self.source != "openrouter" or self.raw_decision is None:
                raise ValueError("SUCCESS requires an OpenRouter decision")
        if self.status == "FALLBACK" and self.source != "fallback":
            raise ValueError("FALLBACK requires fallback source")
        if self.status == "FAIL" and not self.error_code:
            raise ValueError("FAIL requires an error_code")
        return self


class QwenProviderError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool,
        status_code: int | None = None,
        schema_fallback_allowed: bool = False,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.status_code = status_code
        self.schema_fallback_allowed = schema_fallback_allowed
        self.retry_after_seconds = retry_after_seconds


class QwenDecisionWorker:
    """Call OpenRouter and return a safe, structured decision-worker outcome."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        client: AsyncQwenHttpClient | None = None,
        validator: AIDecisionValidator | None = None,
        fallback_engine: FallbackRuleEngine | None = None,
        now_provider: NowProvider | None = None,
        sleep: SleepFn = asyncio.sleep,
    ) -> None:
        self.settings = settings or get_settings()
        self.now_provider = now_provider or (lambda: datetime.now(KST))
        self.validator = validator or AIDecisionValidator(
            settings=self.settings,
            now_provider=self.now_provider,
        )
        self.fallback_engine = fallback_engine or FallbackRuleEngine()
        self._sleep = sleep
        self._owned_client = client is None
        self.client = client or httpx.AsyncClient(timeout=self.settings.AI_TIMEOUT_SECONDS)
        self.schema = self._load_schema()
        self.endpoint = (
            self.settings.OPENROUTER_BASE_URL.rstrip("/") + "/chat/completions"
        )

    async def close(self) -> None:
        if self._owned_client and isinstance(self.client, httpx.AsyncClient):
            await self.client.aclose()

    async def __aenter__(self) -> "QwenDecisionWorker":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.close()

    def _load_schema(self) -> dict[str, Any]:
        schema_path = (
            Path(__file__).resolve().parents[2]
            / "docs"
            / "schemas"
            / "ai_decision.schema.json"
        )
        try:
            return json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Unable to load AI decision schema: {schema_path}") from exc

    async def __call__(
        self,
        context: TradingPipelineContext,
        signal: Any,
    ) -> QwenDecisionWorkerResult:
        return await self.decide(context, signal)

    async def decide(
        self,
        context: TradingPipelineContext,
        signal: Any,
    ) -> QwenDecisionWorkerResult:
        if not self.settings.OPENROUTER_API_KEY:
            return self._fallback(
                context,
                signal,
                code="OPENROUTER_API_KEY_MISSING",
                reason="OpenRouter API key is not configured",
                attempts=0,
            )

        messages = self._build_messages(context, signal)
        mode: ResponseFormatMode = "json_schema"
        retries_used = 0
        attempts = 0
        last_error: QwenProviderError | None = None
        schema_fallback_used = False

        while True:
            attempts += 1
            try:
                raw_decision = await self._request_decision(
                    context,
                    messages,
                    mode,
                )
                result_warnings: list[str] = []
                if schema_fallback_used:
                    result_warnings.append("QWEN_RUNTIME_SCHEMA_FALLBACK")
                return QwenDecisionWorkerResult(
                    status="SUCCESS",
                    source="openrouter",
                    raw_decision=raw_decision,
                    reason="OpenRouter Qwen decision completed",
                    attempts=attempts,
                    response_format=mode,
                    warnings=result_warnings,
                )
            except QwenProviderError as exc:
                last_error = exc
                if mode == "json_schema" and exc.schema_fallback_allowed:
                    mode = "json_object"
                    schema_fallback_used = True
                    continue
                if exc.retryable and retries_used < self.settings.AI_MAX_RETRY:
                    delay = self._retry_delay(retries_used, exc.retry_after_seconds)
                    retries_used += 1
                    await self._sleep(delay)
                    continue
                break

        assert last_error is not None
        return self._fallback(
            context,
            signal,
            code=last_error.code,
            reason=str(last_error),
            attempts=attempts,
        )

    async def _request_decision(
        self,
        context: TradingPipelineContext,
        messages: list[dict[str, str]],
        mode: ResponseFormatMode,
    ) -> dict[str, Any] | str:
        try:
            response = await self.client.post(
                self.endpoint,
                headers={
                    "Authorization": f"Bearer {self.settings.OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://github.com/arty1976/trading-program",
                    "X-Title": "Quant Trading Program",
                },
                json={
                    "model": self.settings.OPENROUTER_MODEL,
                    "messages": messages,
                    "response_format": self._response_format(mode),
                    "temperature": 0.1,
                    "stream": False,
                },
                timeout=self.settings.AI_TIMEOUT_SECONDS,
            )
        except httpx.TimeoutException as exc:
            raise QwenProviderError(
                "OPENROUTER_TIMEOUT",
                "OpenRouter request timed out",
                retryable=True,
            ) from exc
        except httpx.TransportError as exc:
            raise QwenProviderError(
                "OPENROUTER_TRANSPORT_ERROR",
                f"OpenRouter transport failed: {mask_string(str(exc))}",
                retryable=True,
            ) from exc

        if response.status_code >= 400:
            raise self._http_error(response, mode)

        try:
            payload = response.json()
        except ValueError as exc:
            raise QwenProviderError(
                "OPENROUTER_RESPONSE_JSON_INVALID",
                "OpenRouter response body was not valid JSON",
                retryable=True,
                status_code=response.status_code,
            ) from exc

        if not isinstance(payload, dict):
            raise QwenProviderError(
                "OPENROUTER_RESPONSE_INVALID",
                "OpenRouter response must be a JSON object",
                retryable=True,
                status_code=response.status_code,
            )
        if payload.get("error"):
            error = payload["error"]
            message = error.get("message") if isinstance(error, dict) else str(error)
            raise QwenProviderError(
                "OPENROUTER_RESPONSE_ERROR",
                mask_string(message or "OpenRouter returned an error"),
                retryable=True,
                status_code=response.status_code,
            )

        choices = payload.get("choices")
        if not isinstance(choices, list) or not choices:
            raise QwenProviderError(
                "OPENROUTER_CHOICES_MISSING",
                "OpenRouter response did not contain choices",
                retryable=True,
                status_code=response.status_code,
            )
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise QwenProviderError(
                "OPENROUTER_MESSAGE_MISSING",
                "OpenRouter choice did not contain a message",
                retryable=True,
                status_code=response.status_code,
            )
        if message.get("refusal"):
            raise QwenProviderError(
                "OPENROUTER_MODEL_REFUSAL",
                "OpenRouter model refused the decision request",
                retryable=False,
                status_code=response.status_code,
            )
        content = message.get("content")
        if not isinstance(content, (dict, str)) or not content:
            raise QwenProviderError(
                "OPENROUTER_CONTENT_INVALID",
                "OpenRouter message content was empty or unsupported",
                retryable=True,
                status_code=response.status_code,
            )

        validation = self.validator.evaluate(content, expected_symbol=context.symbol)
        if validation.status == "FAIL":
            raise QwenProviderError(
                "QWEN_DECISION_INVALID",
                validation.reason or "Qwen decision failed validation",
                retryable=True,
                status_code=response.status_code,
            )
        return content

    def _http_error(
        self,
        response: httpx.Response,
        mode: ResponseFormatMode,
    ) -> QwenProviderError:
        message = f"OpenRouter HTTP {response.status_code}"
        try:
            payload = response.json()
            error = payload.get("error") if isinstance(payload, dict) else None
            if isinstance(error, dict) and error.get("message"):
                message = str(error["message"])
        except ValueError:
            pass
        message = mask_string(message)
        lowered = message.lower()
        schema_fallback_allowed = (
            mode == "json_schema"
            and response.status_code in SCHEMA_FALLBACK_STATUSES
            and any(
                term in lowered
                for term in ("response_format", "json_schema", "structured output")
            )
        )
        retry_after = self._retry_after_seconds(response)
        code_by_status = {
            400: "OPENROUTER_BAD_REQUEST",
            401: "OPENROUTER_UNAUTHORIZED",
            402: "OPENROUTER_PAYMENT_REQUIRED",
            403: "OPENROUTER_FORBIDDEN",
            404: "OPENROUTER_NOT_FOUND",
            408: "OPENROUTER_TIMEOUT",
            413: "OPENROUTER_PAYLOAD_TOO_LARGE",
            422: "OPENROUTER_UNPROCESSABLE",
            429: "OPENROUTER_RATE_LIMITED",
            500: "OPENROUTER_INTERNAL_ERROR",
            502: "OPENROUTER_BAD_GATEWAY",
            503: "OPENROUTER_UNAVAILABLE",
            524: "OPENROUTER_EDGE_TIMEOUT",
            529: "OPENROUTER_PROVIDER_OVERLOADED",
        }
        return QwenProviderError(
            code_by_status.get(response.status_code, "OPENROUTER_HTTP_ERROR"),
            message,
            retryable=response.status_code in RETRYABLE_HTTP_STATUSES,
            status_code=response.status_code,
            schema_fallback_allowed=schema_fallback_allowed,
            retry_after_seconds=retry_after,
        )

    def _response_format(self, mode: ResponseFormatMode) -> dict[str, Any]:
        if mode == "json_object":
            return {"type": "json_object"}
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "ai_decision",
                "strict": True,
                "schema": self.schema,
            },
        }

    def _build_messages(
        self,
        context: TradingPipelineContext,
        signal: Any,
    ) -> list[dict[str, str]]:
        portfolio = context.portfolio_snapshot
        safe_portfolio = {
            key: portfolio.get(key)
            for key in (
                "total_equity",
                "cash",
                "current_symbol_weight",
                "daily_pnl",
                "monthly_pnl",
                "max_drawdown",
                "current_positions",
            )
            if key in portfolio
        }
        market_data = context.market_data
        if hasattr(market_data, "model_dump"):
            market_data = market_data.model_dump(mode="json")
        user_payload = {
            "symbol": context.symbol,
            "trade_date": context.trade_date.isoformat(),
            "signal": signal,
            "market_data": market_data,
            "portfolio": safe_portfolio,
            "market_snapshot": context.market_snapshot,
        }
        return [
            {
                "role": "system",
                "content": (
                    "Return only one JSON object matching the supplied AI decision schema. "
                    "Use only provided data. Never call tools, brokers, or order APIs."
                ),
            },
            {
                "role": "user",
                "content": json.dumps(user_payload, ensure_ascii=False, default=str),
            },
        ]

    def _fallback(
        self,
        context: TradingPipelineContext,
        signal: Any,
        *,
        code: str,
        reason: str,
        attempts: int,
    ) -> QwenDecisionWorkerResult:
        try:
            proposed_action, is_risk_reduction = self._fallback_action(signal)
            fallback_input = FallbackInput(
                symbol=context.symbol,
                current_position_qty=self._current_position_qty(context),
                proposed_action=proposed_action,
                is_risk_reduction=is_risk_reduction,
                timestamp=self._now(),
            )
            fallback_decision = self.fallback_engine.evaluate(fallback_input)
            raw_decision = self._canonical_fallback_decision(
                fallback_decision,
                is_risk_reduction=is_risk_reduction,
            )
            return QwenDecisionWorkerResult(
                status="FALLBACK",
                source="fallback",
                raw_decision=raw_decision,
                fallback_decision=fallback_decision,
                reason=f"{reason}; {fallback_decision.reason}",
                error_code=code,
                warnings=["QWEN_FALLBACK_ACTIVE", code],
                attempts=attempts,
            )
        except Exception as exc:
            logger.error(f"Qwen fallback failed closed: {mask_string(str(exc))}")
            return QwenDecisionWorkerResult(
                status="FAIL",
                source="fallback",
                reason="Qwen provider and fallback engine both failed",
                error_code="QWEN_FALLBACK_FAILED",
                warnings=[code],
                attempts=attempts,
            )

    def _canonical_fallback_decision(
        self,
        fallback: FallbackDecision,
        *,
        is_risk_reduction: bool,
    ) -> dict[str, Any] | None:
        if not fallback.allowed or fallback.action != TradeAction.SELL:
            return None
        now = self._now()
        return {
            "symbol": fallback.symbol,
            "decision": "REDUCE" if is_risk_reduction else "EXIT",
            "confidence": 1.0,
            "target_weight": 0.0,
            "max_order_value": int(self.settings.MAX_SINGLE_ORDER_VALUE_KRW),
            "valid_until": (
                now + timedelta(seconds=self.settings.AI_DECISION_TTL_SECONDS)
            ).isoformat(),
            "reason_codes": ["DATA_ANOMALY_DEFENSIVE"],
            "risk_notes": [],
            "invalidate_if": ["DATA_QUALITY_FAILURE"],
            "reason_text": fallback.reason,
        }

    @staticmethod
    def _fallback_action(signal: Any) -> tuple[TradeAction | None, bool]:
        if isinstance(signal, dict):
            action_value = signal.get("decision", signal.get("action", signal.get("signal")))
            is_risk_reduction = bool(signal.get("is_risk_reduction", False))
        else:
            action_value = signal
            is_risk_reduction = False
        action = str(action_value).upper() if action_value is not None else None
        if action == "REDUCE":
            return TradeAction.SELL, True
        if action == "EXIT":
            return TradeAction.SELL, False
        if action in {member.value for member in TradeAction}:
            return TradeAction(action), is_risk_reduction
        return None, is_risk_reduction

    @staticmethod
    def _current_position_qty(context: TradingPipelineContext) -> int:
        portfolio = context.portfolio_snapshot
        direct = portfolio.get("current_position_qty")
        if isinstance(direct, (int, float)) and not isinstance(direct, bool):
            return max(0, int(direct))
        positions = portfolio.get("current_positions", {})
        if isinstance(positions, dict):
            position = positions.get(context.symbol)
            if isinstance(position, dict):
                quantity = position.get("quantity", position.get("qty", 0))
            else:
                quantity = position
            if isinstance(quantity, (int, float)) and not isinstance(quantity, bool):
                return max(0, int(quantity))
        return 0

    def _now(self) -> datetime:
        now = self.now_provider()
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now_provider must return a timezone-aware datetime")
        return now.astimezone(KST)

    def _retry_delay(
        self,
        retry_index: int,
        retry_after_seconds: float | None,
    ) -> float:
        if retry_after_seconds is not None:
            return min(60.0, max(0.0, retry_after_seconds))
        return self.settings.AI_RETRY_BACKOFF_SECONDS * (2**retry_index)

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return float(value)
        except ValueError:
            return None
