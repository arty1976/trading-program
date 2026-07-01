from __future__ import annotations

from copy import deepcopy

from backend.portfolio.kis_virtual_order_batch_builder import VirtualOrderBatchBuilder
from backend.portfolio.kis_virtual_order_batch_models import VirtualOrderBatchPolicy
from backend.tests.p6i_fixtures import build_snapshot, kis_readout
from backend.tests.p7a_fixtures import NOW, intent, snapshot


def policy(**overrides):
    payload = {
        "symbol_classifications": {
            "000660": {"sector": "TECH", "theme": "AI"},
            "035420": {"sector": "COMMUNICATION", "theme": "PLATFORM"},
        }
    }
    payload.update(overrides)
    return VirtualOrderBatchPolicy.model_validate(payload)


def valid_intents():
    return [
        intent(ref="batch-1", price="1000000"),
        intent(ref="batch-2", symbol="000660", price="500000"),
    ]


def valid_batch(**policy_overrides):
    return VirtualOrderBatchBuilder().build_from_intents(
        valid_intents(), snapshot(), policy=policy(**policy_overrides), now=NOW
    )


def low_cash_snapshot():
    readout = deepcopy(kis_readout())
    readout["cash"] = {
        "available_cash_krw": "1500000",
        "settled_cash_krw": "1500000",
        "total_cash_krw": "1500000",
        "total_equity_krw": "100000000",
    }
    return build_snapshot(readout)
