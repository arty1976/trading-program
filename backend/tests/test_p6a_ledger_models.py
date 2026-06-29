from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from backend.paper_trading.ledger_engine import PaperLedgerEngine, PaperLedgerError
from backend.paper_trading.ledger_models import (
    PaperOrder,
    PaperOrderStatus,
    PaperPosition,
    assert_paper_ledger_safe,
)
from backend.trading.paper_e2e_models import PaperE2ERunRequest
from backend.trading.paper_e2e_runner import PaperE2ERunner


def test_p5j_evidence_creates_only_paper_identifier(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=p6a_market_factory(),
        now=p6a_now,
    )

    assert order.paper_order_id.startswith("PO-")
    assert order.status is PaperOrderStatus.CREATED
    assert order.requested_quantity == 28
    assert order.remaining_quantity == order.requested_quantity
    assert order.network_calls == 0
    assert order.oms_submit_attempted is False
    assert "broker_order_id" not in order.model_dump(mode="json")


def test_order_creation_is_idempotent_for_same_lineage(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    first = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=p6a_market_factory(),
        now=p6a_now,
    )
    second = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=p6a_market_factory(),
        now=p6a_now,
    )

    assert first.paper_order_id == second.paper_order_id
    assert len(engine.snapshot().orders) == 1


def test_non_pass_p5j_manifest_is_rejected(p6a_now):
    blocked = PaperE2ERunner().run(
        PaperE2ERunRequest(daily_target_date=date(2026, 6, 23))
    )
    with pytest.raises(PaperLedgerError, match="P5J_MANIFEST_NOT_PASS"):
        PaperLedgerEngine(
            p5j_manifest=blocked.manifest,
            starting_cash_krw=Decimal("100000000"),
            created_at=p6a_now,
        )


def test_tampered_redacted_preflight_is_rejected(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    tampered = p6a_result.redacted_preflight.model_copy(
        update={"builder_notional_hint_krw": Decimal("999999999")}
    )
    with pytest.raises(PaperLedgerError, match="SUMMARY_TAMPERED"):
        p6a_engine_factory().create_order(
            preflight=tampered,
            market=p6a_market_factory(),
            now=p6a_now,
        )


def test_paper_order_model_rejects_unreconciled_quantities(
    p6a_result,
    p6a_engine_factory,
    p6a_market_factory,
    p6a_now,
):
    engine = p6a_engine_factory()
    order = engine.create_order(
        preflight=p6a_result.redacted_preflight,
        market=p6a_market_factory(),
        now=p6a_now,
    )
    payload = order.model_dump(mode="python")
    payload["filled_quantity"] = 1
    with pytest.raises(ValidationError, match="quantities do not reconcile"):
        PaperOrder.model_validate(payload)


def test_paper_position_market_value_must_reconcile(p6a_now):
    with pytest.raises(ValidationError, match="market value"):
        PaperPosition(
            symbol="005930",
            quantity=10,
            average_cost_krw=Decimal("70000"),
            mark_price_krw=Decimal("71000"),
            market_value_krw=Decimal("1"),
            updated_at=p6a_now,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {"broker_order_id": "real-1"},
        {"account_no": "12345678"},
        {"api_key": "secret"},
        {"raw_kis_payload": {"rt_cd": "0"}},
    ],
)
def test_paper_ledger_safety_rejects_real_identifiers_and_raw_payloads(payload):
    with pytest.raises(ValueError, match="Forbidden paper-ledger field"):
        assert_paper_ledger_safe(payload)
