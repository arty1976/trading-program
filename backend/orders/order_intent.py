"""OrderIntent and CandidateOrderResult models.

OrderIntent is the structured output of CandidateOrderBuilder that feeds
into Risk Guard → OMS.  CandidateOrderResult wraps the intent with status,
violation codes, and audit information so that block reasons are never lost.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class OrderIntent(BaseModel):
    """Candidate order produced by CandidateOrderBuilder.

    ``side`` is always ``"BUY"`` or ``"SELL"``.  AI decisions REDUCE and
    EXIT map to ``"SELL"`` side with the original ``decision`` preserved.
    """

    symbol: str = Field(pattern=r"^[0-9]{6}$")
    side: Literal["BUY", "SELL"]
    decision: Literal["BUY", "SELL", "REDUCE", "EXIT"]
    quantity: int = Field(ge=1)
    price: int = Field(ge=1, description="KRX tick-rounded KRW integer price")
    notional_value: int = Field(ge=1, description="quantity × price")
    order_value: int = Field(
        ge=1,
        description="Alias of notional_value for Risk Guard compatibility",
    )
    order_type: Literal["LIMIT", "MARKET"] = "LIMIT"
    target_weight: float = Field(ge=0.0, le=1.0)
    max_order_value: int = Field(ge=0)
    order_reason: str
    source_decision_id: str | None = None
    client_order_id: str | None = None
    run_id: str
    strategy_id: str
    warnings: list[str] = Field(default_factory=list)

    def to_candidate_order_dict(self) -> dict[str, Any]:
        """Return a dict compatible with Risk Guard expectations.

        Risk Guard and downstream stages expect at minimum:
        ``symbol``, ``side``, ``quantity``, ``price``, ``order_value``,
        ``target_weight``, ``order_type``, ``client_order_id``.
        """
        return {
            "symbol": self.symbol,
            "side": self.side,
            "decision": self.decision,
            "quantity": self.quantity,
            "price": self.price,
            "order_value": self.order_value,
            "notional_value": self.notional_value,
            "order_type": self.order_type,
            "target_weight": self.target_weight,
            "max_order_value": self.max_order_value,
            "order_reason": self.order_reason,
            "source_decision_id": self.source_decision_id,
            "client_order_id": self.client_order_id,
            "run_id": self.run_id,
            "strategy_id": self.strategy_id,
            "warnings": list(self.warnings),
        }


class CandidateOrderResult(BaseModel):
    """Result wrapper for CandidateOrderBuilder.build().

    Preserves block reasons and violation codes even when the builder
    decides not to produce an OrderIntent (status == "BLOCKED").
    """

    status: Literal["PASS", "BLOCKED"]
    order_intent: OrderIntent | None = None
    reason: str | None = None
    violation_codes: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
