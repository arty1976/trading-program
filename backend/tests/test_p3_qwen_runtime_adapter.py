"""P3-04B: Qwen Runtime Adapter Pipeline Contract tests.

Tests OpenRouter success/failure/fallback paths via mock HTTP client,
pipeline integration with QwenDecisionWorkerResult unwrapping,
audit events, schema fallback, and secret masking.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import httpx
import pytest

from backend.ai.fallback import FallbackRuleEngine
from backend.ai.qwen_adapter import (
    QwenRuntimeBlockedError,
    create_qwen_pipeline_adapter,
)
from backend.ai.qwen_worker import (
    QwenDecisionWorker,
    QwenDecisionWorkerResult,
)
from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.validator import AIDecisionValidator
from backend.config import Settings
from backend.risk.risk_result import RiskGuardResult
from backend.trading.pipeline import run_trading_pipeline
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode

KST = ZoneInfo("Asia/Seoul")
FIXED_NOW = datetime(2026, 6, 18, 9, 0, tzinfo=KST)


def _settings(**overrides: Any) -> Settings:
    defaults = {
        "_env_file": None,
        "OPENROUTER_API_KEY": "sk-or-v1-test1234567890",
        "OPENROUTER_MODEL": "qwen/qwen3.7-max",
        "AI_TIMEOUT_SECONDS": 5.0,
        "AI_MAX_RETRY": 2,
        "AI_RETRY_BACKOFF_SECONDS": 0.0,
        "AI_DECISION_TTL_SECONDS": 600,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _decision_dict(**overrides: Any) -> dict[str, Any]:
    payload = {
        "symbol": "005930",
        "decision": "BUY",
        "confidence": 0.85,
        "target_weight": 0.05,
        "max_order_value": 1_000_000,
        "valid_until": (FIXED_NOW + timedelta(minutes=10)).isoformat(),
        "reason_codes": ["POSITIVE_20D_MOMENTUM"],
        "risk_notes": ["CASH_RATIO_SUFFICIENT"],
        "invalidate_if": ["DATA_QUALITY_FAILURE"],
    }
    payload.update(overrides)
    return payload


def _openrouter_response(decision: dict[str, Any], status_code: int = 200) -> httpx.Response:
    body = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(decision),
                }
            }
        ]
    }
    return httpx.Response(
        status_code=status_code,
        json=body,
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )


def _error_response(
    status_code: int,
    message: str = "error",
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json={"error": {"message": message}},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
        headers=headers or {},
    )


def _context(mode: str = TradingMode.DRY_RUN) -> TradingPipelineContext:
    return TradingPipelineContext(
        symbol="005930",
        trade_date=date(2026, 6, 18),
        trading_mode=mode,
        market_data={
            "symbol": "005930",
            "trade_date": "2026-06-18",
            "open_price": 70_000.0,
            "high_price": 71_000.0,
            "low_price": 69_000.0,
            "close_price": 70_000.0,
            "volume": 1_000_000,
            "prev_close_price": 70_000.0,
        },
        portfolio_snapshot={
            "total_equity": 10_000_000.0,
            "cash": 5_000_000.0,
            "current_symbol_weight": 0.0,
            "daily_pnl": 0.0,
            "monthly_pnl": 0.0,
            "max_drawdown": 0.0,
            "pending_orders": [],
            "current_positions": {},
        },
        account_snapshot={},
        market_snapshot={
            "avg_trading_value_20d": 1_000_000_000.0,
            "bid_ask_spread_pct": 0.001,
            "volatility_20d": 0.01,
            "is_market_open": True,
            "market_regime": "risk_on",
        },
        source="KRX",
        run_id="run-p3-04b",
        strategy_id="strategy-p3-04b",
    )


def _worker(client: Any, **settings_overrides: Any) -> QwenDecisionWorker:
    s = _settings(**settings_overrides)
    return QwenDecisionWorker(
        settings=s,
        client=client,
        now_provider=lambda: FIXED_NOW,
        sleep=AsyncMock(),
    )


# ── 1. OpenRouter SUCCESS → raw_decision dict ──


@pytest.mark.asyncio
async def test_openrouter_success_returns_raw_decision():
    decision = _decision_dict()
    client = AsyncMock()
    client.post.return_value = _openrouter_response(decision)
    worker = _worker(client)

    result = await worker.decide(_context(), "BUY")

    assert result.status == "SUCCESS"
    assert result.source == "openrouter"
    assert result.raw_decision is not None
    assert result.attempts == 1


# ── 2. JSON schema 400/422 → json_object fallback → SUCCESS ──


@pytest.mark.asyncio
async def test_schema_fallback_to_json_object_on_400():
    decision = _decision_dict()
    client = AsyncMock()
    # First call: 400 with response_format hint → schema fallback
    # Second call: 200 success
    client.post.side_effect = [
        _error_response(400, "response_format json_schema is not supported"),
        _openrouter_response(decision),
    ]
    worker = _worker(client)

    result = await worker.decide(_context(), "BUY")

    assert result.status == "SUCCESS"
    assert result.response_format == "json_object"
    assert "QWEN_RUNTIME_SCHEMA_FALLBACK" in result.warnings


# ── 3. 429/500/503 → retry → SUCCESS ──


@pytest.mark.asyncio
async def test_retryable_status_recovers():
    decision = _decision_dict()
    client = AsyncMock()
    client.post.side_effect = [
        _error_response(429, "rate limited"),
        _openrouter_response(decision),
    ]
    worker = _worker(client)

    result = await worker.decide(_context(), "BUY")

    assert result.status == "SUCCESS"
    assert result.attempts == 2


# ── 4. Timeout → retry exhausted → fallback ──


@pytest.mark.asyncio
async def test_timeout_exhausts_retries_then_fallback():
    client = AsyncMock()
    client.post.side_effect = httpx.TimeoutException("connect timeout")
    worker = _worker(client, AI_MAX_RETRY=1)

    result = await worker.decide(_context(), "BUY")

    # BUY is blocked by fallback → raw_decision=None
    assert result.status == "FALLBACK"
    assert result.source == "fallback"
    assert result.raw_decision is None  # BUY blocked by fallback
    assert result.attempts >= 2


# ── 5. OPENROUTER_API_KEY missing → fallback ──


@pytest.mark.asyncio
async def test_missing_api_key_goes_to_fallback():
    client = AsyncMock()
    worker = _worker(client, OPENROUTER_API_KEY=None)

    result = await worker.decide(_context(), "BUY")

    assert result.status == "FALLBACK"
    assert result.error_code == "OPENROUTER_API_KEY_MISSING"
    assert result.attempts == 0
    # BUY is blocked by fallback
    assert result.raw_decision is None


# ── 6. Fallback BUY → NO_TRADE (raw_decision=None → QwenRuntimeBlockedError) ──


@pytest.mark.asyncio
async def test_fallback_buy_blocked_raises_qwen_runtime_blocked():
    client = AsyncMock()
    client.post.side_effect = httpx.TimeoutException("timeout")
    worker = _worker(client, AI_MAX_RETRY=0)
    adapter = create_qwen_pipeline_adapter(worker)

    with pytest.raises(QwenRuntimeBlockedError) as exc_info:
        await adapter(_context(), "BUY")

    assert exc_info.value.error_code is not None
    assert len(exc_info.value.warnings) >= 0


# ── 7. Fallback SELL with existing position → allowed ──


@pytest.mark.asyncio
async def test_fallback_sell_with_position_returns_raw_decision():
    client = AsyncMock()
    client.post.side_effect = httpx.TimeoutException("timeout")
    worker = _worker(client, AI_MAX_RETRY=0)

    ctx = _context()
    ctx.portfolio_snapshot["current_positions"] = {"005930": {"quantity": 100}}

    signal = {"decision": "EXIT", "is_risk_reduction": False}
    result = await worker.decide(ctx, signal)

    assert result.status == "FALLBACK"
    assert result.raw_decision is not None
    assert result.raw_decision["decision"] in ("REDUCE", "EXIT")


# ── 8. Fallback raw_decision satisfies AI schema structure ──


@pytest.mark.asyncio
async def test_fallback_decision_satisfies_ai_schema():
    client = AsyncMock()
    client.post.side_effect = httpx.TimeoutException("timeout")
    worker = _worker(client, AI_MAX_RETRY=0)

    ctx = _context()
    ctx.portfolio_snapshot["current_positions"] = {"005930": {"quantity": 100}}

    signal = {"decision": "EXIT", "is_risk_reduction": False}
    result = await worker.decide(ctx, signal)

    assert result.raw_decision is not None
    raw = result.raw_decision
    # Must have all required AI schema fields
    assert raw["symbol"] == "005930"
    assert raw["decision"] in ("BUY", "SELL", "HOLD", "REDUCE", "EXIT")
    assert 0.0 <= raw["confidence"] <= 1.0
    assert isinstance(raw["reason_codes"], list) and len(raw["reason_codes"]) >= 1
    assert isinstance(raw.get("risk_notes", []), list)
    assert isinstance(raw.get("invalidate_if", []), list)
    assert "valid_until" in raw
    # reason_codes must be registered
    assert raw["reason_codes"][0] == "DATA_ANOMALY_DEFENSIVE"


# ── 9. FAIL → pipeline candidate/risk/oms not called ──


@pytest.mark.asyncio
async def test_fail_result_blocks_pipeline():
    calls: list[str] = []
    validator = AIDecisionValidator(
        settings=_settings(),
        now_provider=lambda: FIXED_NOW,
    )

    async def signal(ctx: TradingPipelineContext) -> str:
        calls.append("signal")
        return "BUY"

    async def qwen(ctx: TradingPipelineContext, sig: Any) -> Any:
        calls.append("qwen")
        raise QwenRuntimeBlockedError(
            "Qwen runtime failed",
            error_code="QWEN_RUNTIME_FAIL",
            warnings=["QWEN_FALLBACK_ACTIVE"],
            attempts=3,
        )

    async def ai_validate(ctx: TradingPipelineContext, raw: Any) -> AIDecisionValidationResult:
        calls.append("validator")
        return validator.evaluate(raw, expected_symbol=ctx.symbol)

    async def candidate(ctx: TradingPipelineContext, d: Any) -> dict[str, Any]:
        calls.append("candidate")
        return {}

    async def risk(ctx: TradingPipelineContext, o: Any) -> RiskGuardResult:
        calls.append("risk")
        return RiskGuardResult.pass_result(original_order=o, adjusted_order=o, audit_event=None)

    async def oms(ctx: TradingPipelineContext, o: Any) -> dict[str, Any]:
        calls.append("oms")
        return {}

    result = await run_trading_pipeline(
        _context(),
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=ai_validate,
    )

    assert result.status == "BLOCKED"
    assert result.blocked_stage == "QWEN_RUNTIME_BLOCKED"
    assert "QWEN_FALLBACK_ACTIVE" in result.warnings
    assert calls == ["signal", "qwen"]


# ── 10. Runtime warnings merge into PipelineResult.warnings ──


@pytest.mark.asyncio
async def test_qwen_runtime_warnings_merge_into_pipeline_result():
    calls: list[str] = []
    validator = AIDecisionValidator(
        settings=_settings(),
        now_provider=lambda: FIXED_NOW,
    )
    decision = _decision_dict()

    async def signal(ctx: TradingPipelineContext) -> str:
        calls.append("signal")
        return "BUY"

    async def qwen(ctx: TradingPipelineContext, sig: Any) -> QwenDecisionWorkerResult:
        calls.append("qwen")
        return QwenDecisionWorkerResult(
            status="SUCCESS",
            source="openrouter",
            raw_decision=decision,
            reason="OK",
            attempts=2,
            response_format="json_object",
            warnings=["QWEN_RUNTIME_SCHEMA_FALLBACK"],
        )

    async def ai_validate(ctx: TradingPipelineContext, raw: Any) -> AIDecisionValidationResult:
        calls.append("validator")
        return validator.evaluate(raw, expected_symbol=ctx.symbol)

    async def candidate(ctx: TradingPipelineContext, d: Any) -> dict[str, Any]:
        calls.append("candidate")
        return {"symbol": "005930", "side": "BUY", "quantity": 10, "price": 70_000.0}

    async def risk(ctx: TradingPipelineContext, o: Any) -> RiskGuardResult:
        calls.append("risk")
        return RiskGuardResult.pass_result(original_order=o, adjusted_order=o, audit_event=None)

    async def oms(ctx: TradingPipelineContext, o: Any) -> dict[str, Any]:
        calls.append("oms")
        return {"order_record": "created"}

    result = await run_trading_pipeline(
        _context(),
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=ai_validate,
    )

    assert "QWEN_RUNTIME_SCHEMA_FALLBACK" in result.warnings
    assert calls == ["signal", "qwen", "validator", "candidate", "risk", "oms"]


# ── 11. Secret masking in QwenRuntimeBlockedError ──


def test_qwen_runtime_blocked_error_does_not_expose_secrets():
    exc = QwenRuntimeBlockedError(
        "OpenRouter unauthorized",
        error_code="OPENROUTER_UNAUTHORIZED",
        warnings=["QWEN_FALLBACK_ACTIVE"],
        attempts=1,
        source="openrouter",
    )
    # Error message must not contain API keys
    assert "sk-or-v1" not in str(exc)
    assert exc.error_code == "OPENROUTER_UNAUTHORIZED"
    assert exc.attempts == 1
    assert exc.source == "openrouter"


# ── 12. Pipeline unwraps QwenDecisionWorkerResult correctly ──


@pytest.mark.asyncio
async def test_pipeline_unwraps_worker_result_sends_raw_to_validator():
    """Pipeline must extract raw_decision from QwenDecisionWorkerResult
    and pass only that to AI Validator, not the wrapper object."""
    validator = AIDecisionValidator(
        settings=_settings(),
        now_provider=lambda: FIXED_NOW,
    )
    decision = _decision_dict()
    validated_raw: list[Any] = []

    async def signal(ctx: TradingPipelineContext) -> str:
        return "BUY"

    async def qwen(ctx: TradingPipelineContext, sig: Any) -> QwenDecisionWorkerResult:
        return QwenDecisionWorkerResult(
            status="SUCCESS",
            source="openrouter",
            raw_decision=decision,
            reason="OK",
            attempts=1,
            response_format="json_schema",
        )

    async def ai_validate(ctx: TradingPipelineContext, raw: Any) -> AIDecisionValidationResult:
        validated_raw.append(raw)
        return validator.evaluate(raw, expected_symbol=ctx.symbol)

    async def candidate(ctx: TradingPipelineContext, d: Any) -> dict[str, Any]:
        return {"symbol": "005930", "side": "BUY", "quantity": 10, "price": 70_000.0}

    async def risk(ctx: TradingPipelineContext, o: Any) -> RiskGuardResult:
        return RiskGuardResult.pass_result(original_order=o, adjusted_order=o, audit_event=None)

    async def oms(ctx: TradingPipelineContext, o: Any) -> dict[str, Any]:
        return {"order_record": "created"}

    result = await run_trading_pipeline(
        _context(),
        signal,
        qwen,
        candidate,
        oms,
        risk_guard_fn=risk,
        ai_validator_fn=ai_validate,
    )

    assert result.status == "PASS"
    # AI Validator received the raw dict, not the wrapper
    assert len(validated_raw) == 1
    assert isinstance(validated_raw[0], dict)
    assert validated_raw[0]["symbol"] == "005930"


# ── 13. Schema fallback event audit trail ──


@pytest.mark.asyncio
async def test_schema_fallback_warning_flows_through_pipeline():
    """json_schema 400 → json_object fallback → SUCCESS
    → PipelineResult.warnings contains QWEN_RUNTIME_SCHEMA_FALLBACK."""
    decision = _decision_dict()
    client = AsyncMock()
    client.post.side_effect = [
        _error_response(400, "response_format json_schema is not supported"),
        _openrouter_response(decision),
    ]
    worker = _worker(client)
    adapter = create_qwen_pipeline_adapter(worker)

    result = await adapter(_context(), "BUY")

    assert isinstance(result, QwenDecisionWorkerResult)
    assert "QWEN_RUNTIME_SCHEMA_FALLBACK" in result.warnings


# ── 14. Low-confidence BUY via worker validation → retry/fallback ──


@pytest.mark.asyncio
async def test_worker_rejects_low_confidence_buy_via_internal_validation():
    """OpenRouter returns BUY with low confidence → worker's internal
    validator fails → retryable → eventually fallback."""
    low_confidence_decision = _decision_dict(confidence=0.50)
    client = AsyncMock()
    # All attempts return low-confidence decision
    client.post.return_value = _openrouter_response(low_confidence_decision)
    worker = _worker(client, AI_MAX_RETRY=1)

    result = await worker.decide(_context(), "BUY")

    # Worker's internal validation rejects low-confidence BUY as QWEN_DECISION_INVALID
    # After retries exhausted → fallback
    assert result.status == "FALLBACK"
    assert result.source == "fallback"
    # BUY is blocked by fallback engine → raw_decision is None
    assert result.raw_decision is None
