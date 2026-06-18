"""Pipeline adapter for QwenDecisionWorker.

Converts QwenDecisionWorkerResult into a contract that
run_trading_pipeline() can consume safely. Emits Qwen runtime
audit events without exposing raw API responses or secrets.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

from backend.ai.qwen_worker import QwenDecisionWorker, QwenDecisionWorkerResult
from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from backend.logging_utils import get_logger
from backend.trading.pipeline_context import TradingPipelineContext

logger = get_logger(__name__)


class QwenRuntimeBlockedError(Exception):
    """Raised when the Qwen runtime blocks a decision safely."""

    def __init__(
        self,
        reason: str,
        *,
        error_code: str,
        warnings: list[str] | None = None,
        attempts: int = 0,
        source: str | None = None,
        response_format: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.error_code = error_code
        self.warnings = warnings or []
        self.attempts = attempts
        self.source = source
        self.response_format = response_format


def _qwen_runtime_event(
    context: TradingPipelineContext,
    result: QwenDecisionWorkerResult,
    *,
    event_type: str,
    status: str,
    blocked_stage: str | None = None,
    reason: str | None = None,
) -> AuditEvent:
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=blocked_stage,
        reason=reason or result.reason or "Qwen runtime event",
        warnings=result.warnings,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


async def _emit_audit(
    context: TradingPipelineContext,
    result: QwenDecisionWorkerResult,
) -> None:
    """Emit appropriate Qwen runtime audit events based on result status."""
    if result.status == "SUCCESS":
        event_type = "QWEN_RUNTIME_SUCCESS"
        status = "PASS"
    elif result.status == "FALLBACK":
        event_type = "QWEN_RUNTIME_FALLBACK"
        status = "WARN"
    else:
        event_type = "QWEN_RUNTIME_BLOCKED"
        status = "BLOCKED"

    event = _qwen_runtime_event(
        context,
        result,
        event_type=event_type,
        status=status,
    )
    log_audit_event(event)
    await save_audit_event_to_db(event)

    # Emit separate schema fallback event if applicable
    if "QWEN_RUNTIME_SCHEMA_FALLBACK" in result.warnings:
        schema_event = _qwen_runtime_event(
            context,
            result,
            event_type="QWEN_RUNTIME_SCHEMA_FALLBACK",
            status="WARN",
            reason="json_schema mode unsupported, fell back to json_object",
        )
        log_audit_event(schema_event)
        await save_audit_event_to_db(schema_event)


def create_qwen_pipeline_adapter(
    worker: QwenDecisionWorker,
) -> Callable[[TradingPipelineContext, Any], Awaitable[QwenDecisionWorkerResult]]:
    """Create a pipeline-compatible qwen_decision_fn from a QwenDecisionWorker.

    Returns QwenDecisionWorkerResult for SUCCESS/FALLBACK (with raw_decision).
    Raises QwenRuntimeBlockedError for FAIL or FALLBACK without raw_decision.
    The pipeline unwraps the result: raw_decision goes to AI Validator,
    warnings merge into PipelineResult.warnings.
    """

    async def _adapter(
        context: TradingPipelineContext,
        signal: Any,
    ) -> QwenDecisionWorkerResult:
        result = await worker.decide(context, signal)

        # Always emit audit events for observability
        await _emit_audit(context, result)

        if result.status == "FAIL":
            raise QwenRuntimeBlockedError(
                result.reason or "Qwen runtime failed",
                error_code=result.error_code or "QWEN_RUNTIME_FAIL",
                warnings=result.warnings,
                attempts=result.attempts,
                source=result.source,
                response_format=result.response_format,
            )

        if result.status == "FALLBACK" and result.raw_decision is None:
            raise QwenRuntimeBlockedError(
                result.reason or "Qwen fallback produced no actionable decision",
                error_code=result.error_code or "QWEN_FALLBACK_NO_DECISION",
                warnings=result.warnings,
                attempts=result.attempts,
                source=result.source,
                response_format=result.response_format,
            )

        # SUCCESS or FALLBACK with raw_decision
        return result

    return _adapter
