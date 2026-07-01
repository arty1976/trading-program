"""P7F deterministic multi-order execution-plan models (no-submit gate).

P7F consumes a P7E READY ``StoredVirtualOrderBatch`` and produces a
deterministic execution plan for a paper/simulated session: item ordering,
paper session binding, per-item planned order refs, rollback policy, and
partial-failure evidence.  It never submits an order and never contacts an
order/hashkey/signing/cash-order/OMS endpoint.  Only paper_session_id,
execution_plan_id, and simulated_order_refs are used; no broker_order_id,
account number, token, secret, hashkey, tr_id, or raw payload is stored.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


KIS_VIRTUAL_BATCH_EXECUTION_SCHEMA_VERSION = "p7f.v1"

ORDER_SUBMISSION_DISABLED_CODE = "ORDER_SUBMISSION_DISABLED"


class ExecutionRollbackPolicy(StrEnum):
    ALL_OR_NONE = "ALL_OR_NONE"
    BEST_EFFORT = "BEST_EFFORT"


class ExecutionItemFailureAction(StrEnum):
    ROLLBACK_ALL = "ROLLBACK_ALL"
    SKIP_ITEM = "SKIP_ITEM"


# SELL executes before BUY so that simulated proceeds are never assumed as
# available cash for the buy legs (no immediate netting).
_SIDE_RANK = {"SELL": 0, "BUY": 1}


class ExecutionPlanItem(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_index: int = Field(ge=0)
    item_index: int = Field(ge=0)
    client_intent_ref: str = Field(min_length=1, max_length=120)
    symbol: str = Field(pattern=r"^\d{6}$")
    side: Literal["BUY", "SELL"]
    quantity: int = Field(gt=0)
    limit_price_krw: Decimal = Field(gt=0)
    planned_order_ref: str = Field(pattern=r"^PO-[0-9a-f]{24}$")
    boundary_decision_id: str = Field(pattern=r"^VOB-[0-9a-f]{24}$")
    boundary_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    intent_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    notional_krw: Decimal = Field(gt=0)
    estimated_cash_impact_krw: Decimal
    position_delta_quantity: int
    on_failure: ExecutionItemFailureAction


class PartialFailureScenario(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    failed_execution_index: int = Field(ge=0)
    failed_client_intent_ref: str = Field(min_length=1, max_length=120)
    rolled_back_refs: list[str] = Field(default_factory=list)
    skipped_refs: list[str] = Field(default_factory=list)
    continued_refs: list[str] = Field(default_factory=list)


class KisVirtualBatchExecutionPlan(BaseModel):
    """Safe, deterministic execution plan bound to a paper session."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    execution_plan_id: str = Field(pattern=r"^VXP-[0-9a-f]{24}$")
    status: Literal["PLAN_CREATED"] = "PLAN_CREATED"
    schema_version: str = KIS_VIRTUAL_BATCH_EXECUTION_SCHEMA_VERSION
    environment: Literal["virtual"] = "virtual"
    batch_id: str = Field(pattern=r"^VOBT-[0-9a-f]{24}$")
    batch_output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    portfolio_snapshot_id: str = Field(min_length=1, max_length=120)
    paper_session_id: str = Field(pattern=r"^PS-[0-9a-f]{24}$")
    item_count: int = Field(gt=0)
    rollback_policy: ExecutionRollbackPolicy
    ordered_items: list[ExecutionPlanItem] = Field(min_length=1)
    partial_failure_scenarios: list[PartialFailureScenario] = Field(min_length=1)
    replay_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    created_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("created_at")
    @classmethod
    def validate_created_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_plan(self) -> "KisVirtualBatchExecutionPlan":
        if self.item_count != len(self.ordered_items):
            raise ValueError("item_count does not match ordered_items")
        if len(self.partial_failure_scenarios) != len(self.ordered_items):
            raise ValueError("partial-failure scenarios must cover every item")
        expected_indices = list(range(len(self.ordered_items)))
        if [item.execution_index for item in self.ordered_items] != expected_indices:
            raise ValueError("execution_index must be contiguous from zero")
        keys = [
            (_SIDE_RANK[item.side], item.symbol, item.item_index)
            for item in self.ordered_items
        ]
        if keys != sorted(keys):
            raise ValueError("ordered_items must be SELL-before-BUY, then symbol/index")
        refs = [item.planned_order_ref for item in self.ordered_items]
        if len(refs) != len(set(refs)):
            raise ValueError("planned_order_ref values must be unique")
        expected_failure_action = (
            ExecutionItemFailureAction.ROLLBACK_ALL
            if self.rollback_policy is ExecutionRollbackPolicy.ALL_OR_NONE
            else ExecutionItemFailureAction.SKIP_ITEM
        )
        if any(item.on_failure is not expected_failure_action for item in self.ordered_items):
            raise ValueError("item failure action must match rollback policy")
        if kis_virtual_batch_execution_replay_fingerprint(self) != self.replay_fingerprint:
            raise ValueError("execution plan replay fingerprint mismatch")
        if kis_virtual_batch_execution_fingerprint(self) != self.output_fingerprint:
            raise ValueError("execution plan fingerprint mismatch")
        if self.execution_plan_id != "VXP-" + self.output_fingerprint[:24]:
            raise ValueError("execution plan ID mismatch")
        return self

    def model_post_init(self, __context: Any) -> None:
        assert_virtual_order_safe(self.model_dump(mode="json"))


def kis_virtual_batch_execution_replay_fingerprint(
    plan: KisVirtualBatchExecutionPlan | dict[str, Any],
) -> str:
    payload = _payload(plan)
    return paper_fingerprint(
        {
            "schema_version": KIS_VIRTUAL_BATCH_EXECUTION_SCHEMA_VERSION,
            "batch_id": payload.get("batch_id"),
            "batch_output_fingerprint": payload.get("batch_output_fingerprint"),
            "paper_session_id": payload.get("paper_session_id"),
            "rollback_policy": payload.get("rollback_policy"),
            "ordered_items": payload.get("ordered_items"),
            "partial_failure_scenarios": payload.get("partial_failure_scenarios"),
        }
    )


def kis_virtual_batch_execution_fingerprint(
    plan: KisVirtualBatchExecutionPlan | dict[str, Any],
) -> str:
    payload = _payload(plan)
    payload.setdefault("schema_version", KIS_VIRTUAL_BATCH_EXECUTION_SCHEMA_VERSION)
    payload.pop("execution_plan_id", None)
    payload.pop("output_fingerprint", None)
    payload.pop("created_at", None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="json") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value
