import json
from typing import Callable, Any, Awaitable
from backend.data.quality_guard import DataQualityGuard, GuardResult, DataQualityError
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from pydantic import BaseModel, Field

class PipelineResult(BaseModel):
    status: str  # "PASS", "WARN", "FAIL", "BLOCKED", "MANUAL_APPROVAL_REQUIRED"
    blocked_stage: str | None = None
    reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    audit_event: AuditEvent | None = None
    order_record: Any | None = None

async def run_trading_pipeline(
    context: TradingPipelineContext,
    signal_engine_fn: Callable[[TradingPipelineContext], Awaitable[Any]],
    qwen_decision_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
    candidate_order_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
    oms_submit_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
) -> PipelineResult:
    """
    Executes the sequential trading pipeline stages starting with Data Quality checks.
    
    Stages:
      1. Data Quality Gate (using DataQualityGuard)
      2. Signal Generation
      3. Qwen Decision Worker
      4. Candidate Order Generation
      5. OMS Order Submission
    """
    # 1. Data Quality Gate
    guard_result = DataQualityGuard.validate(context.market_data)
    
    if guard_result.status == "FAIL":
        event = AuditEvent(
            event_type="DATA_QUALITY_VIOLATION",
            status="FAIL",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="DATA_QUALITY_FAIL",
            reason=guard_result.reason,
            warnings=[],
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        raise DataQualityError(f"Data quality FAIL: {guard_result.reason}")
        
    elif guard_result.status == "WARN":
        if context.trading_mode == TradingMode.LIVE_AUTO:
            event = AuditEvent(
                event_type="DATA_QUALITY_VIOLATION",
                status="BLOCKED",
                symbol=context.symbol,
                trading_mode=context.trading_mode,
                blocked_stage="DATA_QUALITY_WARN_LIVE_AUTO_BLOCKED",
                reason=f"Data quality WARN in live_auto mode: {guard_result.warnings}",
                warnings=guard_result.warnings,
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(event)
            await save_audit_event_to_db(event)
            raise DataQualityError(f"Data quality WARN in live_auto mode: {guard_result.warnings}")
        else:
            # For other modes, log the warning
            event = AuditEvent(
                event_type="DATA_QUALITY_WARN",
                status="WARN",
                symbol=context.symbol,
                trading_mode=context.trading_mode,
                blocked_stage=None,
                reason=f"Data quality WARN: {guard_result.warnings}",
                warnings=guard_result.warnings,
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(event)
            await save_audit_event_to_db(event)

    # 2. Signal Generation
    signal = await signal_engine_fn(context)
    if signal == "NO_TRADE":
        event = AuditEvent(
            event_type="SIGNAL_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="SIGNAL_ENGINE_BLOCKED",
            reason="Signal engine generated NO_TRADE",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="SIGNAL_ENGINE_BLOCKED",
            reason="Signal engine generated NO_TRADE",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            audit_event=event,
        )

    # 3. Qwen Decision
    qwen_decision = await qwen_decision_fn(context, signal)
    decision_str = qwen_decision if isinstance(qwen_decision, str) else qwen_decision.get("decision", "HOLD")
    
    if decision_str == "HOLD":
        event = AuditEvent(
            event_type="QWEN_DECISION_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="QWEN_DECISION_BLOCKED",
            reason="Qwen decision is HOLD",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="QWEN_DECISION_BLOCKED",
            reason="Qwen decision is HOLD",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            audit_event=event,
        )

    # 4. Candidate Order Generation
    candidate_order = await candidate_order_fn(context, qwen_decision)
    if candidate_order is None:
        event = AuditEvent(
            event_type="ORDER_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="CANDIDATE_ORDER_BLOCKED",
            reason="Candidate order generation returned None",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="CANDIDATE_ORDER_BLOCKED",
            reason="Candidate order generation returned None",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            audit_event=event,
        )

    # 4b. Live approval mode WARN check: signal/Qwen/candidate can run, but automatic OMS submission is blocked
    if guard_result.status == "WARN" and context.trading_mode == TradingMode.LIVE_APPROVAL:
        event = AuditEvent(
            event_type="ORDER_BLOCKED",
            status="MANUAL_APPROVAL_REQUIRED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason=f"Data quality WARN in live_approval: manual approval required. warnings={guard_result.warnings}",
            warnings=guard_result.warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="MANUAL_APPROVAL_REQUIRED",
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason="Manual approval required due to data quality warning in live_approval mode",
            warnings=guard_result.warnings,
            audit_event=event,
        )

    # 5. OMS Submission
    order_record = await oms_submit_fn(context, candidate_order)
    if order_record is None:
        event = AuditEvent(
            event_type="OMS_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason="OMS order submission returned None",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason="OMS order submission returned None",
            warnings=guard_result.warnings if guard_result.status == "WARN" else [],
            audit_event=event,
        )

    # Pipeline executed successfully
    status = "WARN" if guard_result.status == "WARN" else "PASS"
    event = AuditEvent(
        event_type="PIPELINE_SUCCESS",
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=None,
        reason="Pipeline executed successfully",
        warnings=guard_result.warnings if guard_result.status == "WARN" else [],
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )
    log_audit_event(event)
    await save_audit_event_to_db(event)
    return PipelineResult(
        status=status,
        warnings=guard_result.warnings if guard_result.status == "WARN" else [],
        audit_event=event,
        order_record=order_record,
    )
