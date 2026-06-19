"""Candidate order audit events."""

from __future__ import annotations

from typing import Any

from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from backend.trading.pipeline_context import TradingPipelineContext


def candidate_order_audit_event(
    context: TradingPipelineContext,
    *,
    event_type: str,
    status: str,
    reason: str,
    warnings: list[str] | None = None,
    blocked_stage: str | None = None,
) -> AuditEvent:
    """Create an audit event for a candidate order stage outcome.

    Event types:
    - ``CANDIDATE_ORDER_CREATED``: OrderIntent successfully built.
    - ``CANDIDATE_ORDER_BLOCKED``: builder returned BLOCKED (e.g. qty=0).
    - ``CANDIDATE_ORDER_ADJUSTED``: quantity was reduced due to limits.
    """
    return AuditEvent(
        event_type=event_type,
        status=status,
        symbol=context.symbol,
        trading_mode=context.trading_mode,
        blocked_stage=blocked_stage,
        reason=reason,
        warnings=warnings or [],
        run_id=context.run_id,
        strategy_id=context.strategy_id,
    )


async def record_candidate_order_event(
    context: TradingPipelineContext,
    *,
    event_type: str,
    status: str,
    reason: str,
    warnings: list[str] | None = None,
    blocked_stage: str | None = None,
) -> AuditEvent:
    """Create, log, and persist a candidate order audit event."""
    event = candidate_order_audit_event(
        context,
        event_type=event_type,
        status=status,
        reason=reason,
        warnings=warnings,
        blocked_stage=blocked_stage,
    )
    log_audit_event(event)
    await save_audit_event_to_db(event)
    return event
