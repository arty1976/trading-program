"""Deterministic P7I promotion and companion metric evidence."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_batch_execution_persistence_models import (
    BatchPaperRunStatus,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    PaperRunReadinessInput,
    paper_run_readiness_input_fingerprint,
)
from backend.portfolio.kis_virtual_paper_promotion_models import (
    PaperRunPromotionEvidence,
    PaperRunPromotionStatus,
    paper_run_promotion_fingerprint,
)
from backend.tests.p7h_fixtures import P7H_NOW


P7I_NOW = P7H_NOW


def promotion(
    index: int,
    *,
    status: PaperRunPromotionStatus = PaperRunPromotionStatus.READY,
    failed_count: int = 0,
    skipped_count: int = 0,
    cash_impact_krw: Decimal | str = Decimal("100000"),
) -> PaperRunPromotionEvidence:
    run_status = (
        BatchPaperRunStatus.COMPLETED
        if not failed_count and not skipped_count
        else BatchPaperRunStatus.FAILED
    )
    item_count = 2
    executed_count = item_count - failed_count - skipped_count
    ledger = paper_fingerprint({"p7i-ledger": index})
    seed = paper_fingerprint({"p7i-source": index})
    payload = {
        "paper_run_id": "VPR-" + seed[:24],
        "execution_plan_id": "VXP-" + paper_fingerprint({"plan": index})[:24],
        "paper_session_id": "PS-" + paper_fingerprint({"session": index})[:24],
        "status": status.value,
        "paper_run_status": run_status.value,
        "item_count": item_count,
        "executed_count": executed_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "total_cash_impact_krw": Decimal(cash_impact_krw),
        "total_position_delta": {"005930": index + 1},
        "ledger_fingerprint": ledger,
        "replay_fingerprint": ledger,
        "reason_codes": [
            "P7H_OPERATOR_REVIEW_APPROVED"
            if status is PaperRunPromotionStatus.READY
            else "P7H_OPERATOR_REVIEW_REJECTED"
        ],
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = paper_run_promotion_fingerprint(payload)
    return PaperRunPromotionEvidence(
        promotion_id="VPP-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        created_at=P7I_NOW,
        **payload,
    )


def readiness_input(
    index: int,
    *,
    status: PaperRunPromotionStatus = PaperRunPromotionStatus.READY,
    failed_count: int = 0,
    skipped_count: int = 0,
    pnl_proxy_krw: Decimal | str = Decimal("50000"),
    rollback_count: int = 0,
) -> PaperRunReadinessInput:
    source = promotion(
        index,
        status=status,
        failed_count=failed_count,
        skipped_count=skipped_count,
        cash_impact_krw=Decimal("100000") if index % 2 == 0 else Decimal("-80000"),
    )
    payload = {
        "promotion": source.model_dump(mode="json"),
        "strategy_id": f"strategy-{index % 2}",
        "batch_id": "VOBT-" + paper_fingerprint({"batch": index})[:24],
        "session_date": date(2026, 6, 25) + timedelta(days=index),
        "symbols": ["005930", f"{660 + index:06d}"],
        "gross_notional_krw": Decimal("1000000") + index,
        "estimated_cost_krw": Decimal("150") + index,
        "estimated_tax_krw": Decimal("1000") + index,
        "estimated_slippage_krw": Decimal("500") + index,
        "pnl_proxy_krw": Decimal(pnl_proxy_krw),
        "rollback_count": rollback_count,
    }
    fingerprint = paper_run_readiness_input_fingerprint(payload)
    return PaperRunReadinessInput(input_fingerprint=fingerprint, **payload)


def ready_inputs(count: int = 3) -> list[PaperRunReadinessInput]:
    return [readiness_input(index) for index in range(count)]
