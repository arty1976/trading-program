import json
from datetime import datetime
from zoneinfo import ZoneInfo
from pydantic import BaseModel, Field
from typing import Any

from backend.logging_utils.logger import get_logger
from backend.security.masking import mask_string
from backend.db.session import get_session
from backend.db.models.trade import AuditLog

logger = get_logger("audit.event")

class AuditEvent(BaseModel):
    event_type: str
    status: str
    symbol: str
    trading_mode: str
    blocked_stage: str | None = None
    reason: str | None = None
    warnings: list[str] = Field(default_factory=list)
    run_id: str
    strategy_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(ZoneInfo("Asia/Seoul")))

def log_audit_event(event: AuditEvent) -> None:
    """Logs the audit event to standard logs with secret masking."""
    payload = event.model_dump()
    payload["timestamp"] = payload["timestamp"].isoformat()
    raw_json = json.dumps(payload, ensure_ascii=False)
    masked_json = mask_string(raw_json)
    logger.info(f"AUDIT_EVENT: {masked_json}")

async def save_audit_event_to_db(event: AuditEvent) -> bool:
    """
    Tries to write the audit event to the database.
    If database is unavailable, returns False instead of raising an error.
    """
    try:
        payload = event.model_dump()
        payload["timestamp"] = payload["timestamp"].isoformat()
        raw_json = json.dumps(payload, ensure_ascii=False)
        masked_json = mask_string(raw_json)
        masked_payload = json.loads(masked_json)
        
        audit_log = AuditLog(
            timestamp=event.timestamp,
            action=event.event_type,
            entity_type="symbol",
            entity_id=event.symbol,
            details=masked_payload,
        )
        
        async with get_session() as session:
            session.add(audit_log)
        return True
    except Exception as e:
        logger.warning(f"Failed to persist audit event to DB: {e}. Proceeding without DB persistence.")
        return False
