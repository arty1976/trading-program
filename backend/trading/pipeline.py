from inspect import isawaitable
from typing import Callable, Any, Awaitable
from backend.ai.validator import AIDecisionPayload, AIDecisionValidator
from backend.ai.validation_result import AIDecisionValidationResult
from backend.ai.qwen_adapter import QwenRuntimeBlockedError
from backend.ai.qwen_worker import QwenDecisionWorkerResult
from backend.data.quality_guard import DataQualityGuard, DataQualityError
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from backend.risk.guard import RiskGuard
from backend.risk.risk_events import save_risk_event_to_db
from backend.risk.risk_result import RiskGuardInput, RiskGuardResult
from backend.trading.approval_gate import OperatorApprovalResult, OperatorApprovalGate
from backend.trading.live_auto_gate import LiveAutoGateResult, LiveAutoReleaseGate
from backend.execution.order_state_machine import OrderStateError
from pydantic import BaseModel, Field

class PipelineResult(BaseModel):
    status: str  # "PASS", "WARN", "FAIL", "BLOCKED", "MANUAL_APPROVAL_REQUIRED"
    blocked_stage: str | None = None
    reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    audit_event: AuditEvent | None = None
    order_record: Any | None = None
    risk_result: RiskGuardResult | None = None
    risk_event: AuditEvent | None = None
    candidate_order: Any | None = None
    adjusted_order: Any | None = None
    validated_decision: AIDecisionPayload | None = None
    ai_validation_result: AIDecisionValidationResult | None = None
    ai_validation_event: AuditEvent | None = None
    operator_approval_result: OperatorApprovalResult | None = None
    operator_approval_event: AuditEvent | None = None
    live_auto_gate_result: LiveAutoGateResult | None = None
    live_auto_gate_event: AuditEvent | None = None


RiskGuardFn = Callable[
    [TradingPipelineContext, Any],
    Awaitable[RiskGuardResult] | RiskGuardResult | dict[str, Any],
]

AIDecisionValidatorFn = Callable[
    [TradingPipelineContext, Any],
    Awaitable[AIDecisionValidationResult | AIDecisionPayload | dict[str, Any] | str]
    | AIDecisionValidationResult
    | AIDecisionPayload
    | dict[str, Any]
    | str,
]

LiveAutoGateFn = Callable[
    [
        TradingPipelineContext,
        Any,
        RiskGuardResult,
        AIDecisionValidationResult,
        OperatorApprovalResult | None,
    ],
    Awaitable[LiveAutoGateResult],
]
SafetyLatchCheckFn = Callable[[], Awaitable[None]]
AlertReadinessFn = Callable[[str], Awaitable[None]]


async def _evaluate_ai_decision(
    context: TradingPipelineContext,
    qwen_decision: Any,
    ai_validator_fn: AIDecisionValidatorFn | None,
) -> AIDecisionValidationResult:
    if ai_validator_fn is None:
        return AIDecisionValidator().evaluate(
            qwen_decision,
            expected_symbol=context.symbol,
        )

    maybe_result = ai_validator_fn(context, qwen_decision)
    result = await maybe_result if isawaitable(maybe_result) else maybe_result
    if isinstance(result, AIDecisionValidationResult):
        return result
    if isinstance(result, AIDecisionPayload):
        normalized_result = result.model_dump(mode="json", exclude_none=True)
    elif isinstance(result, (dict, str)):
        normalized_result = result
    else:
        raise TypeError(
            "ai_validator_fn returned unsupported result type: "
            f"{type(result)}"
        )
    return AIDecisionValidator().evaluate(
        normalized_result,
        expected_symbol=context.symbol,
    )


def _ai_validation_event(
    context: TradingPipelineContext,
    *,
    event_type: str,
    status: str,
    blocked_stage: str | None,
    reason: str,
    warnings: list[str],
) -> AuditEvent:
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=blocked_stage,
        reason=reason,
        warnings=warnings,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


def _build_risk_input(
    context: TradingPipelineContext,
    candidate_order: Any,
    qwen_decision: Any,
) -> RiskGuardInput:
    return RiskGuardInput(
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        candidate_order=candidate_order,
        qwen_decision=qwen_decision,
        portfolio_snapshot=context.portfolio_snapshot,
        account_snapshot=context.account_snapshot,
        market_snapshot=context.market_snapshot,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


async def _evaluate_risk_guard(
    context: TradingPipelineContext,
    candidate_order: Any,
    qwen_decision: Any,
    risk_guard_fn: RiskGuardFn | None,
) -> RiskGuardResult:
    if risk_guard_fn is None:
        result = RiskGuard().evaluate(
            _build_risk_input(context, candidate_order, qwen_decision)
        )
    else:
        maybe_result = risk_guard_fn(context, candidate_order)
        result = await maybe_result if isawaitable(maybe_result) else maybe_result

    if isinstance(result, RiskGuardResult):
        return result
    if isinstance(result, dict):
        return RiskGuardResult(**result)
    raise TypeError(f"risk_guard_fn returned unsupported result type: {type(result)}")


def _risk_event(
    context: TradingPipelineContext,
    risk_result: RiskGuardResult,
    *,
    event_type: str,
    status: str,
    blocked_stage: str | None,
    reason: str | None = None,
) -> AuditEvent:
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=blocked_stage,
        reason=reason or risk_result.reason,
        warnings=risk_result.warnings,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


async def _record_risk_result(
    context: TradingPipelineContext,
    risk_result: RiskGuardResult,
    event: AuditEvent | None = None,
) -> tuple[RiskGuardResult, AuditEvent]:
    risk_event = event or risk_result.audit_event or _risk_event(
        context,
        risk_result,
        event_type=f"RISK_GUARD_{risk_result.status}",
        status=risk_result.status,
        blocked_stage=None,
    )
    logged_result = risk_result.model_copy(update={"audit_event": risk_event})
    log_audit_event(risk_event)
    await save_audit_event_to_db(risk_event)
    await save_risk_event_to_db(context, logged_result)
    return logged_result, risk_event


async def _record_ai_validation_result(
    result: AIDecisionValidationResult,
    event: AuditEvent,
) -> tuple[AIDecisionValidationResult, AuditEvent]:
    logged_result = result.model_copy(update={"audit_event": event})
    log_audit_event(event)
    await save_audit_event_to_db(event)
    return logged_result, event

async def run_trading_pipeline(
    context: TradingPipelineContext,
    signal_engine_fn: Callable[[TradingPipelineContext], Awaitable[Any]],
    qwen_decision_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
    candidate_order_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
    oms_submit_fn: Callable[[TradingPipelineContext, Any], Awaitable[Any]],
    risk_guard_fn: RiskGuardFn | None = None,
    ai_validator_fn: AIDecisionValidatorFn | None = None,
    approval_gate_fn: Callable[[TradingPipelineContext, Any], Awaitable[OperatorApprovalResult]] | None = None,
    live_auto_gate_fn: LiveAutoGateFn | None = None,
    safety_latch_check_fn: SafetyLatchCheckFn | None = None,
    alert_readiness_fn: AlertReadinessFn | None = None,
) -> PipelineResult:
    """
    Executes the sequential trading pipeline stages starting with Data Quality checks.
    
    Stages:
      1. Data Quality Gate (using DataQualityGuard)
      2. Signal Generation
      3. Qwen Decision Worker
      4. AI Decision Validator
      5. Candidate Order Generation
      6. Risk Guard
      7. OMS Order Submission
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
    qwen_runtime_warnings: list[str] = []
    try:
        qwen_output = await qwen_decision_fn(context, signal)
    except QwenRuntimeBlockedError as exc:
        event = AuditEvent(
            event_type="QWEN_RUNTIME_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="QWEN_RUNTIME_BLOCKED",
            reason=exc.reason,
            warnings=exc.warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="QWEN_RUNTIME_BLOCKED",
            reason=exc.reason,
            warnings=exc.warnings,
            audit_event=event,
        )

    # Unwrap QwenDecisionWorkerResult if the adapter returned the full result
    if isinstance(qwen_output, QwenDecisionWorkerResult):
        qwen_runtime_warnings = list(qwen_output.warnings)
        qwen_decision = qwen_output.raw_decision
    else:
        qwen_decision = qwen_output

    # 4. AI Decision Validator
    quality_warnings = guard_result.warnings if guard_result.status == "WARN" else []
    try:
        ai_validation_result = await _evaluate_ai_decision(
            context,
            qwen_decision,
            ai_validator_fn,
        )
    except Exception as exc:
        ai_validation_result = AIDecisionValidationResult.fail_result(
            reason=f"AI Decision Validator failed closed: {exc}",
            violation_codes=["AI_VALIDATOR_RUNTIME_ERROR"],
        )

    ai_warnings = ai_validation_result.warnings
    validation_warnings = quality_warnings + qwen_runtime_warnings + ai_warnings

    if ai_validation_result.status == "FAIL" or not ai_validation_result.is_allowed:
        reason = ai_validation_result.reason or "AI Decision Validator rejected Qwen output"
        event = _ai_validation_event(
            context,
            event_type="AI_DECISION_VALIDATION_BLOCKED",
            status="BLOCKED",
            blocked_stage="AI_DECISION_VALIDATOR_BLOCKED",
            reason=reason,
            warnings=validation_warnings,
        )
        ai_validation_result, ai_validation_event = await _record_ai_validation_result(
            ai_validation_result,
            event,
        )
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="AI_DECISION_VALIDATOR_BLOCKED",
            reason=reason,
            warnings=validation_warnings,
            audit_event=event,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
        )

    if ai_validation_result.status == "WARN":
        if context.trading_mode == TradingMode.LIVE_AUTO:
            reason = "AI Decision Validator WARN blocks automatic OMS submission in live_auto"
            event = _ai_validation_event(
                context,
                event_type="AI_DECISION_VALIDATION_BLOCKED",
                status="BLOCKED",
                blocked_stage="AI_DECISION_VALIDATOR_WARN_LIVE_AUTO_BLOCKED",
                reason=reason,
                warnings=validation_warnings,
            )
            ai_validation_result, ai_validation_event = await _record_ai_validation_result(
                ai_validation_result,
                event,
            )
            return PipelineResult(
                status="BLOCKED",
                blocked_stage="AI_DECISION_VALIDATOR_WARN_LIVE_AUTO_BLOCKED",
                reason=reason,
                warnings=validation_warnings,
                audit_event=event,
                validated_decision=ai_validation_result.validated_decision,
                ai_validation_result=ai_validation_result,
                ai_validation_event=ai_validation_event,
            )


        event_type = "AI_DECISION_VALIDATION_WARN"
        event_status = "WARN"
    else:
        event_type = "AI_DECISION_VALIDATION_PASS"
        event_status = "PASS"

    event = _ai_validation_event(
        context,
        event_type=event_type,
        status=event_status,
        blocked_stage=None,
        reason=ai_validation_result.reason or "AI decision validation passed",
        warnings=validation_warnings,
    )
    ai_validation_result, ai_validation_event = await _record_ai_validation_result(
        ai_validation_result,
        event,
    )
    validated_decision = ai_validation_result.validated_decision

    decision_str = validated_decision.decision
    
    if decision_str == "HOLD":
        event = AuditEvent(
            event_type="QWEN_DECISION_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="QWEN_DECISION_BLOCKED",
            reason="Qwen decision is HOLD",
            warnings=validation_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="QWEN_DECISION_BLOCKED",
            reason="Qwen decision is HOLD",
            warnings=validation_warnings,
            audit_event=event,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
        )

    # 5. Candidate Order Generation
    canonical_decision = validated_decision.model_dump(mode="json", exclude_none=True)
    candidate_order = await candidate_order_fn(context, canonical_decision)
    if candidate_order is None:
        event = AuditEvent(
            event_type="ORDER_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="CANDIDATE_ORDER_BLOCKED",
            reason="Candidate order generation returned None",
            warnings=validation_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="CANDIDATE_ORDER_BLOCKED",
            reason="Candidate order generation returned None",
            warnings=validation_warnings,
            audit_event=event,
            candidate_order=candidate_order,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
        )

    # 6. Risk Guard
    risk_result = await _evaluate_risk_guard(
        context, candidate_order, canonical_decision, risk_guard_fn
    )
    risk_warnings = risk_result.warnings
    combined_warnings = validation_warnings + risk_warnings

    if risk_result.status == "FAIL" or not risk_result.is_allowed:
        event = _risk_event(
            context,
            risk_result,
            event_type="RISK_GUARD_BLOCKED",
            status="BLOCKED",
            blocked_stage="RISK_GUARD_BLOCKED",
        )
        risk_result, risk_event = await _record_risk_result(context, risk_result, event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="RISK_GUARD_BLOCKED",
            reason=risk_result.reason,
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=risk_result.adjusted_order,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
        )

    if risk_result.status == "WARN":
        if context.trading_mode == TradingMode.LIVE_AUTO:
            event = _risk_event(
                context,
                risk_result,
                event_type="RISK_GUARD_BLOCKED",
                status="BLOCKED",
                blocked_stage="RISK_GUARD_WARN_LIVE_AUTO_BLOCKED",
                reason="Risk Guard WARN blocks automatic OMS submission in live_auto",
            )
            risk_result, risk_event = await _record_risk_result(
                context, risk_result, event
            )
            return PipelineResult(
                status="BLOCKED",
                blocked_stage="RISK_GUARD_WARN_LIVE_AUTO_BLOCKED",
                reason="Risk Guard WARN blocks automatic OMS submission in live_auto",
                warnings=combined_warnings,
                audit_event=event,
                risk_result=risk_result,
                risk_event=risk_event,
                candidate_order=candidate_order,
                adjusted_order=risk_result.adjusted_order,
                validated_decision=validated_decision,
                ai_validation_result=ai_validation_result,
                ai_validation_event=ai_validation_event,
            )

    risk_result, risk_event = await _record_risk_result(context, risk_result)

    # 6. Operator Approval Gate Check
    order_to_submit = (
        risk_result.adjusted_order
        if risk_result.adjusted_order is not None
        else candidate_order
    )

    approval_res: OperatorApprovalResult | None = None
    if context.trading_mode != TradingMode.LIVE_AUTO:
        if approval_gate_fn is None:
            approval_gate_fn = OperatorApprovalGate().process_approval

        try:
            approval_res = await approval_gate_fn(context, order_to_submit)
        except OrderStateError as exc:
            event = AuditEvent(
                event_type="OPERATOR_APPROVAL_REJECTED",
                status="BLOCKED",
                symbol=context.symbol,
                trading_mode=context.trading_mode,
                blocked_stage="OPERATOR_APPROVAL_GATE",
                reason=str(exc),
                warnings=combined_warnings,
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(event)
            await save_audit_event_to_db(event)
            return PipelineResult(
                status="BLOCKED",
                blocked_stage="OPERATOR_APPROVAL_GATE",
                reason=str(exc),
                warnings=combined_warnings,
                audit_event=event,
                risk_result=risk_result,
                risk_event=risk_event,
                candidate_order=candidate_order,
                adjusted_order=order_to_submit,
                validated_decision=validated_decision,
                ai_validation_result=ai_validation_result,
                ai_validation_event=ai_validation_event,
            )

    if approval_res is not None and approval_res.status != "APPROVED":
        event_type = f"OPERATOR_APPROVAL_{approval_res.status}"
        event = AuditEvent(
            event_type=event_type,
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="OPERATOR_APPROVAL_GATE",
            reason=approval_res.reason or f"Operator approval status: {approval_res.status}",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="OPERATOR_APPROVAL_GATE",
            reason=approval_res.reason or f"Operator approval status: {approval_res.status}",
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
            operator_approval_result=approval_res,
            operator_approval_event=event,
        )

    # 7. Final Live Auto Release Gate
    if live_auto_gate_fn is None:
        live_auto_gate_fn = LiveAutoReleaseGate(
            data_quality_status=guard_result.status
        ).evaluate
    try:
        live_auto_result = await live_auto_gate_fn(
            context,
            order_to_submit,
            risk_result,
            ai_validation_result,
            approval_res,
        )
    except Exception:
        event = AuditEvent(
            event_type="LIVE_AUTO_RELEASE_GATE_ERROR",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="LIVE_AUTO_RELEASE_GATE_ERROR",
            reason="Live auto release gate could not be evaluated",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="LIVE_AUTO_RELEASE_GATE_ERROR",
            reason="Live auto release gate could not be evaluated",
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
            operator_approval_result=approval_res,
            live_auto_gate_event=event,
        )

    live_auto_event = live_auto_result.audit_event
    if live_auto_event is not None:
        log_audit_event(live_auto_event)
        await save_audit_event_to_db(live_auto_event)
    if not live_auto_result.is_allowed or live_auto_result.status != "PASS":
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="LIVE_AUTO_RELEASE_GATE_BLOCKED",
            reason=live_auto_result.reason,
            warnings=combined_warnings + live_auto_result.warnings,
            audit_event=live_auto_event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
            operator_approval_result=approval_res,
            live_auto_gate_result=live_auto_result,
            live_auto_gate_event=live_auto_event,
        )

    # 8. Alert delivery readiness immediately before OMS submission.
    if alert_readiness_fn is None:
        from backend.alerts.facade import ensure_alert_delivery_ready

        alert_readiness_fn = ensure_alert_delivery_ready
    try:
        await alert_readiness_fn(str(context.trading_mode))
    except Exception:
        event = AuditEvent(
            event_type="ALERT_DELIVERY_NOT_READY",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="ALERT_DELIVERY_NOT_READY",
            reason="Critical alert delivery is failed or unavailable",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="ALERT_DELIVERY_NOT_READY",
            reason="Critical alert delivery is failed or unavailable",
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
            operator_approval_result=approval_res,
            live_auto_gate_result=live_auto_result,
            live_auto_gate_event=live_auto_event,
        )

    # 9. Durable safety latch immediately before OMS submission.
    if safety_latch_check_fn is None:
        from backend.risk.safety_latch import DurableSafetyLatchService

        safety_latch_check_fn = DurableSafetyLatchService().assert_clear
    try:
        await safety_latch_check_fn()
    except Exception:
        event = AuditEvent(
            event_type="DURABLE_SAFETY_LATCH_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="DURABLE_SAFETY_LATCH",
            reason="Durable safety-latch state is tripped or unavailable",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="DURABLE_SAFETY_LATCH",
            reason="Durable safety-latch state is tripped or unavailable",
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
            operator_approval_result=approval_res,
            live_auto_gate_result=live_auto_result,
            live_auto_gate_event=live_auto_event,
        )

    # 10. OMS Submission
    order_record = await oms_submit_fn(context, order_to_submit)
    if order_record is None:
        event = AuditEvent(
            event_type="OMS_BLOCKED",
            status="BLOCKED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason="OMS order submission returned None",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )
        log_audit_event(event)
        await save_audit_event_to_db(event)
        return PipelineResult(
            status="BLOCKED",
            blocked_stage="OMS_SUBMIT_BLOCKED",
            reason="OMS order submission returned None",
            warnings=combined_warnings,
            audit_event=event,
            risk_result=risk_result,
            risk_event=risk_event,
            candidate_order=candidate_order,
            adjusted_order=order_to_submit,
            validated_decision=validated_decision,
            ai_validation_result=ai_validation_result,
            ai_validation_event=ai_validation_event,
        )

    # Pipeline executed successfully
    status = "WARN" if combined_warnings else "PASS"
    event = AuditEvent(
        event_type="PIPELINE_SUCCESS",
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=None,
        reason="Pipeline executed successfully",
        warnings=combined_warnings,
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )
    log_audit_event(event)
    await save_audit_event_to_db(event)

    approval_event = None
    if approval_res is not None:
        approval_event = AuditEvent(
            event_type="OPERATOR_APPROVAL_APPROVED" if approval_res.operator_name != "SYSTEM" else "OPERATOR_APPROVAL_AUTO_APPROVED",
            status="APPROVED",
            symbol=context.symbol,
            trading_mode=context.trading_mode,
            blocked_stage=None,
            reason=approval_res.reason or "Approved",
            warnings=combined_warnings,
            run_id=context.run_id,
            strategy_id=context.strategy_id,
        )

    return PipelineResult(
        status=status,
        warnings=combined_warnings,
        audit_event=event,
        order_record=order_record,
        risk_result=risk_result,
        risk_event=risk_event,
        candidate_order=candidate_order,
        adjusted_order=order_to_submit,
        validated_decision=validated_decision,
        ai_validation_result=ai_validation_result,
        ai_validation_event=ai_validation_event,
        operator_approval_result=approval_res,
        operator_approval_event=approval_event,
        live_auto_gate_result=live_auto_result,
        live_auto_gate_event=live_auto_event,
    )
