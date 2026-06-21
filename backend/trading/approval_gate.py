import asyncio
import hashlib
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any
from pydantic import BaseModel

from backend.db.session import get_session
from backend.db.models.trade import OperatorApproval
from backend.trading.pipeline_context import TradingPipelineContext
from backend.trading.trading_modes import TradingMode
from backend.execution.order_state_machine import OrderStateError
from backend.logging.audit_events import AuditEvent, log_audit_event, save_audit_event_to_db
from sqlalchemy import select, update

logger = logging.getLogger(__name__)
KST = ZoneInfo("Asia/Seoul")


class OperatorApprovalResult(BaseModel):
    status: str  # APPROVED, REJECTED, EXPIRED
    operator_name: str | None = None
    reason: str | None = None
    approval_id: str | None = None


class OperatorApprovalGate:
    """
    Operator Approval Gate that checks, records, and awaits human operator decisions
    for order intents. Implements database polling for live_approval and auto-approval
    for simulated modes.
    """

    def __init__(
        self,
        polling_interval: float | None = None,
        max_wait_seconds: int | None = None,
    ) -> None:
        from backend.config import get_settings
        settings = get_settings()
        self.polling_interval = (
            polling_interval
            if polling_interval is not None
            else settings.OPERATOR_APPROVAL_POLL_INTERVAL_SECONDS
        )
        self.max_wait_seconds = (
            max_wait_seconds
            if max_wait_seconds is not None
            else settings.OPERATOR_APPROVAL_MAX_WAIT_SECONDS
        )
        self.default_ttl_seconds = settings.OPERATOR_APPROVAL_DEFAULT_TTL_SECONDS
        if self.polling_interval <= 0:
            raise ValueError("polling_interval must be greater than zero")
        if self.max_wait_seconds <= 0:
            raise ValueError("max_wait_seconds must be greater than zero")

    async def process_approval(
        self, context: TradingPipelineContext, intent: Any
    ) -> OperatorApprovalResult:
        """
        Processes operator approval. Persists a PENDING request in the DB.
        Auto-approves for dry_run, paper_trading, and kis_virtual.
        Polls for live_approval until approved, rejected, or expired.
        Fails closed for live_auto.
        """
        now_kst = datetime.now(KST)
        date_str = now_kst.strftime("%Y%m%d")

        # Extract details snapshot
        if hasattr(intent, "model_dump"):
            details = intent.model_dump(mode="json")
        elif isinstance(intent, dict):
            details = intent
        else:
            details = {}

        # Determininistic unique approval_id
        intent_id = getattr(intent, "order_intent_id", None) or details.get("order_intent_id")
        if not intent_id:
            import uuid
            intent_id = f"INT_TEMP_{uuid.uuid4().hex[:12].upper()}"

        hash_input = f"{intent_id}:{date_str}:{now_kst.isoformat()}"
        short_hash = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()[:8].upper()
        approval_id = f"APP_{date_str}_{short_hash}"

        # Resolve other intent parameters
        symbol = getattr(intent, "symbol", None) or details.get("symbol") or ""
        side = getattr(intent, "side", None) or details.get("side") or "BUY"
        decision = getattr(intent, "decision", None) or details.get("decision") or side
        quantity = int(getattr(intent, "quantity", None) or details.get("quantity") or 0)
        price = float(getattr(intent, "price", None) or details.get("price") or 0.0)
        notional_value = float(getattr(intent, "notional_value", None) or details.get("notional_value") or (quantity * price))
        client_order_id = getattr(intent, "client_order_id", None) or details.get("client_order_id")

        # Expiry time
        valid_until_raw = getattr(intent, "valid_until", None) or details.get("valid_until")
        if valid_until_raw:
            if isinstance(valid_until_raw, str):
                try:
                    valid_until = datetime.fromisoformat(valid_until_raw)
                except ValueError:
                    valid_until = now_kst + timedelta(seconds=self.default_ttl_seconds)
            else:
                valid_until = valid_until_raw
        else:
            valid_until = now_kst + timedelta(seconds=self.default_ttl_seconds)
        valid_until = _as_kst(valid_until)

        # 1. Persist the PENDING record in DB
        async with get_session() as session:
            db_approval = OperatorApproval(
                approval_id=approval_id,
                order_intent_id=intent_id,
                client_order_id=client_order_id,
                symbol=symbol,
                side=side,
                decision=decision,
                quantity=quantity,
                price=price,
                notional_value=notional_value,
                status="PENDING",
                valid_until=valid_until,
                details=details,
            )
            session.add(db_approval)
            await session.commit()

        # 2. Fork by Trading Mode
        trading_mode = context.trading_mode

        if trading_mode in (TradingMode.DRY_RUN, TradingMode.PAPER_TRADING, TradingMode.KIS_VIRTUAL, "dry_run", "paper_trading", "kis_virtual"):
            # Auto-approve
            async with get_session() as session:
                stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
                db_result = await session.execute(stmt)
                db_record = db_result.scalar_one()
                db_record.status = "APPROVED"
                db_record.operator_name = "SYSTEM"
                db_record.reason = "Auto-approved in simulated mode"
                await session.commit()

            # Log audit event
            audit_ev = AuditEvent(
                event_type="OPERATOR_APPROVAL_AUTO_APPROVED",
                status="APPROVED",
                symbol=symbol,
                trading_mode=trading_mode,
                blocked_stage=None,
                reason="Auto-approved in simulated mode",
                warnings=[],
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(audit_ev)
            await save_audit_event_to_db(audit_ev)
            await _enqueue_approval_alert(
                context,
                event_type="OPERATOR_APPROVAL_APPROVED",
                severity="INFO",
                approval_id=approval_id,
                symbol=symbol,
                message="Simulated-mode approval completed",
            )

            return OperatorApprovalResult(
                status="APPROVED",
                operator_name="SYSTEM",
                reason="Auto-approved in simulated mode",
                approval_id=approval_id,
            )

        elif trading_mode in (TradingMode.LIVE_APPROVAL, "live_approval"):
            # Await manual approval via DB polling
            audit_ev = AuditEvent(
                event_type="OPERATOR_APPROVAL_REQUESTED",
                status="PENDING",
                symbol=symbol,
                trading_mode=trading_mode,
                blocked_stage="OPERATOR_APPROVAL_GATE",
                reason=f"Manual approval requested. approval_id={approval_id}",
                warnings=[],
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(audit_ev)
            await save_audit_event_to_db(audit_ev)
            await _enqueue_approval_alert(
                context,
                event_type="OPERATOR_APPROVAL_REQUESTED",
                severity="WARNING",
                approval_id=approval_id,
                symbol=symbol,
                message="Manual operator approval is required",
            )

            start_time = datetime.now(KST)
            # Safe wait upper limit
            end_wait_time = start_time + timedelta(seconds=self.max_wait_seconds)
            max_expiry_time = min(valid_until, end_wait_time)

            logger.info(f"[ApprovalGate] Awaiting manual approval for {approval_id}. Timeout: {max_expiry_time}")

            while datetime.now(KST) < max_expiry_time:
                await asyncio.sleep(self.polling_interval)
                
                async with get_session() as session:
                    stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
                    db_result = await session.execute(stmt)
                    db_record = db_result.scalar_one_or_none()
                    if not db_record:
                        # Record missing? Fail closed
                        raise OrderStateError(f"Approval request {approval_id} disappeared from database.")
                    
                    if db_record.status == "APPROVED":
                        audit_ev = AuditEvent(
                            event_type="OPERATOR_APPROVAL_APPROVED",
                            status="APPROVED",
                            symbol=symbol,
                            trading_mode=trading_mode,
                            blocked_stage=None,
                            reason=db_record.reason or "Approved by operator",
                            warnings=[],
                            run_id=context.run_id,
                            strategy_id=context.strategy_id,
                        )
                        log_audit_event(audit_ev)
                        await save_audit_event_to_db(audit_ev)
                        await _enqueue_approval_alert(
                            context,
                            event_type="OPERATOR_APPROVAL_APPROVED",
                            severity="INFO",
                            approval_id=approval_id,
                            symbol=symbol,
                            message="Operator approved the pending order",
                        )

                        return OperatorApprovalResult(
                            status="APPROVED",
                            operator_name=db_record.operator_name,
                            reason=db_record.reason,
                            approval_id=approval_id,
                        )

                    elif db_record.status == "REJECTED":
                        audit_ev = AuditEvent(
                            event_type="OPERATOR_APPROVAL_REJECTED",
                            status="REJECTED",
                            symbol=symbol,
                            trading_mode=trading_mode,
                            blocked_stage="OPERATOR_APPROVAL_GATE",
                            reason=db_record.reason or "Rejected by operator",
                            warnings=[],
                            run_id=context.run_id,
                            strategy_id=context.strategy_id,
                        )
                        log_audit_event(audit_ev)
                        await save_audit_event_to_db(audit_ev)
                        await _enqueue_approval_alert(
                            context,
                            event_type="OPERATOR_APPROVAL_REJECTED",
                            severity="WARNING",
                            approval_id=approval_id,
                            symbol=symbol,
                            message="Operator rejected the pending order",
                        )

                        return OperatorApprovalResult(
                            status="REJECTED",
                            operator_name=db_record.operator_name,
                            reason=db_record.reason,
                            approval_id=approval_id,
                        )

            # Expiry / Timeout
            async with get_session() as session:
                stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
                db_result = await session.execute(stmt)
                db_record = db_result.scalar_one()
                if db_record.status == "PENDING":
                    db_record.status = "EXPIRED"
                    db_record.reason = "Approval request timed out / expired"
                    await session.commit()
                
                final_status = db_record.status

            audit_ev = AuditEvent(
                event_type="OPERATOR_APPROVAL_EXPIRED",
                status=final_status,
                symbol=symbol,
                trading_mode=trading_mode,
                blocked_stage="OPERATOR_APPROVAL_GATE",
                reason=f"Approval request expired (final status={final_status})",
                warnings=[],
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(audit_ev)
            await save_audit_event_to_db(audit_ev)
            await _enqueue_approval_alert(
                context,
                event_type="OPERATOR_APPROVAL_EXPIRED",
                severity="WARNING",
                approval_id=approval_id,
                symbol=symbol,
                message="Operator approval request expired",
            )

            return OperatorApprovalResult(
                status=final_status,
                approval_id=approval_id,
                reason=f"Approval request expired (final status={final_status})",
            )

        else:
            # live_auto or unsupported mode -> fail closed
            logger.error(f"[ApprovalGate] live_auto or invalid mode {trading_mode} is blocked in P3-08.")
            async with get_session() as session:
                stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
                db_result = await session.execute(stmt)
                db_record = db_result.scalar_one()
                db_record.status = "REJECTED"
                db_record.reason = f"Mode {trading_mode} fail-closed block"
                await session.commit()

            audit_ev = AuditEvent(
                event_type="OPERATOR_APPROVAL_REJECTED",
                status="REJECTED",
                symbol=symbol,
                trading_mode=trading_mode,
                blocked_stage="OPERATOR_APPROVAL_GATE",
                reason=f"Mode {trading_mode} fail-closed block",
                warnings=[],
                run_id=context.run_id,
                strategy_id=context.strategy_id,
            )
            log_audit_event(audit_ev)
            await save_audit_event_to_db(audit_ev)
            await _enqueue_approval_alert(
                context,
                event_type="OPERATOR_APPROVAL_REJECTED",
                severity="WARNING",
                approval_id=approval_id,
                symbol=symbol,
                message="Unsupported trading mode was rejected",
            )

            raise OrderStateError(f"OperatorApprovalGate does not support mode: {trading_mode}")


# Helper APIs for Operator Management


async def _enqueue_approval_alert(
    context: TradingPipelineContext,
    *,
    event_type: str,
    severity: str,
    approval_id: str,
    symbol: str,
    message: str,
) -> None:
    from backend.alerts.facade import enqueue_operational_alert

    await enqueue_operational_alert(
        event_type=event_type,
        severity=severity,
        title=event_type.replace("_", " ").title(),
        message=message,
        symbol=symbol,
        trading_mode=str(context.trading_mode),
        run_id=context.run_id,
        strategy_id=context.strategy_id,
        entity_type="operator_approval",
        entity_id=approval_id,
        dedupe_key=f"{event_type}:{approval_id}",
        details={},
        require_persistence_in_live=True,
    )

async def approve_operator_request(
    approval_id: str,
    operator_name: str,
    reason: str | None = None,
) -> OperatorApproval:
    """Atomically approve a non-expired pending request."""
    return await _decide_operator_request(
        approval_id=approval_id,
        operator_name=operator_name,
        reason=reason,
        target_status="APPROVED",
    )


async def reject_operator_request(
    approval_id: str,
    operator_name: str,
    reason: str | None = None,
) -> OperatorApproval:
    """Atomically reject a non-expired pending request."""
    return await _decide_operator_request(
        approval_id=approval_id,
        operator_name=operator_name,
        reason=reason,
        target_status="REJECTED",
    )


async def _decide_operator_request(
    *,
    approval_id: str,
    operator_name: str,
    reason: str | None,
    target_status: str,
) -> OperatorApproval:
    approval_id = approval_id.strip()
    operator_name = operator_name.strip()
    reason = reason.strip() if reason and reason.strip() else None
    if not approval_id or len(approval_id) > 100:
        raise ValueError("approval_id is required and must be at most 100 characters")
    if not operator_name or len(operator_name) > 50:
        raise ValueError("operator_name is required and must be at most 50 characters")
    if reason is not None and len(reason) > 255:
        raise ValueError("reason must be at most 255 characters")
    if target_status not in {"APPROVED", "REJECTED"}:
        raise ValueError(f"unsupported approval status: {target_status}")

    now_kst = datetime.now(KST)
    async with get_session() as session:
        update_result = await session.execute(
            update(OperatorApproval)
            .where(
                OperatorApproval.approval_id == approval_id,
                OperatorApproval.status == "PENDING",
                OperatorApproval.valid_until >= now_kst,
            )
            .values(
                status=target_status,
                operator_name=operator_name,
                reason=reason,
                updated_at=now_kst,
            )
            .returning(OperatorApproval.id)
        )
        updated_id = update_result.scalar_one_or_none()
        if updated_id is not None:
            record = await session.get(OperatorApproval, updated_id)
            if record is None:
                raise RuntimeError("updated approval record disappeared")
            return record

        result = await session.execute(
            select(OperatorApproval).where(
                OperatorApproval.approval_id == approval_id
            )
        )
        record = result.scalar_one_or_none()
        if record is None:
            raise ValueError(f"Approval request {approval_id} not found")

        valid_until = _as_kst(record.valid_until)
        if record.status == "PENDING" and valid_until < now_kst:
            await session.execute(
                update(OperatorApproval)
                .where(
                    OperatorApproval.id == record.id,
                    OperatorApproval.status == "PENDING",
                )
                .values(
                    status="EXPIRED",
                    reason=f"Expired before {target_status.lower()} attempt",
                    updated_at=now_kst,
                )
            )
            await session.commit()
            raise ValueError("Request has expired")

        raise ValueError(
            f"Approval request is not in PENDING state (current: {record.status})"
        )


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
