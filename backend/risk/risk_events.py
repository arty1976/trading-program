"""Optional RiskEvent persistence for Risk Guard outcomes."""

from __future__ import annotations

import json
from typing import Any

from backend.db.models.trade import RiskEvent
from backend.db.session import get_session
from backend.logging_utils import get_logger
from backend.risk.risk_result import RiskGuardResult
from backend.security.masking import mask_string
from backend.trading.pipeline_context import TradingPipelineContext

logger = get_logger(__name__)


async def save_risk_event_to_db(
    context: TradingPipelineContext,
    result: RiskGuardResult,
) -> bool:
    """Persist a masked RiskEvent if the DB is available; never fail the pipeline."""
    try:
        details: dict[str, Any] = {
            "status": result.status,
            "reason": result.reason,
            "violation_codes": result.violation_codes,
            "warnings": result.warnings,
            "risk_score": result.risk_score,
            "run_id": context.run_id,
            "strategy_id": context.strategy_id,
        }
        masked_details = json.loads(mask_string(json.dumps(details, ensure_ascii=False)))
        event_type = (
            result.audit_event.event_type
            if result.audit_event is not None
            else f"RISK_GUARD_{result.status}"
        )
        risk_event = RiskEvent(
            event_type=event_type,
            severity=result.status,
            description=result.reason,
            symbol=context.symbol,
            kill_switch_triggered=False,
            details=masked_details,
        )
        async with get_session() as session:
            session.add(risk_event)
        return True
    except Exception as exc:
        logger.warning(
            f"Failed to persist risk event to DB: {exc}. Proceeding without DB persistence."
        )
        return False
