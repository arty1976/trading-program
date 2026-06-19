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
from sqlalchemy import select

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

    def __init__(self, polling_interval: float = 1.0, max_wait_seconds: int = 300) -> None:
        self.polling_interval = polling_interval
        self.max_wait_seconds = max_wait_seconds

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
                    valid_until = now_kst + timedelta(minutes=5)
            else:
                valid_until = valid_until_raw
        else:
            valid_until = now_kst + timedelta(minutes=5)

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

            raise OrderStateError(f"OperatorApprovalGate does not support mode: {trading_mode}")


# Helper APIs for Operator Management

async def approve_operator_request(
    approval_id: str,
    operator_name: str,
    reason: str | None = None,
) -> OperatorApproval:
    """Approve a pending approval request."""
    if not operator_name or not operator_name.strip():
        raise ValueError("operator_name is required")

    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if not record:
            raise ValueError(f"Approval request {approval_id} not found")

        now_kst = datetime.now(KST)

        # Check expiration first
        valid_until_kst = record.valid_until
        if valid_until_kst.tzinfo is None:
            valid_until_kst = valid_until_kst.replace(tzinfo=KST)

        if valid_until_kst < now_kst:
            record.status = "EXPIRED"
            record.reason = "Expired before approval attempt"
            await session.commit()
            raise ValueError("Request has expired")

        if record.status != "PENDING":
            raise ValueError(f"Approval request is not in PENDING state (current: {record.status})")

        record.status = "APPROVED"
        record.operator_name = operator_name
        record.reason = reason
        await session.commit()
        # Fetch updated record from session
        return record


async def reject_operator_request(
    approval_id: str,
    operator_name: str,
    reason: str | None = None,
) -> OperatorApproval:
    """Reject a pending approval request."""
    if not operator_name or not operator_name.strip():
        raise ValueError("operator_name is required")

    async with get_session() as session:
        stmt = select(OperatorApproval).where(OperatorApproval.approval_id == approval_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if not record:
            raise ValueError(f"Approval request {approval_id} not found")

        now_kst = datetime.now(KST)

        # Check expiration first
        valid_until_kst = record.valid_until
        if valid_until_kst.tzinfo is None:
            valid_until_kst = valid_until_kst.replace(tzinfo=KST)

        if valid_until_kst < now_kst:
            record.status = "EXPIRED"
            record.reason = "Expired before rejection attempt"
            await session.commit()
            raise ValueError("Request has expired")

        if record.status != "PENDING":
            raise ValueError(f"Approval request is not in PENDING state (current: {record.status})")

        record.status = "REJECTED"
        record.operator_name = operator_name
        record.reason = reason
        await session.commit()
        return record
