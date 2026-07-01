"""P7D builder: P7A boundary evaluation plus batch-level impact gate."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.kis_virtual_order_batch_impact import (
    calculate_virtual_order_batch_impact,
)
from backend.portfolio.kis_virtual_order_batch_models import (
    VirtualOrderBatch,
    VirtualOrderBatchItem,
    VirtualOrderBatchPolicy,
    VirtualOrderBatchReadiness,
    VirtualOrderBatchReasonCode,
    VirtualOrderBatchReviewState,
    VirtualOrderBatchSource,
    VirtualOrderBatchStatus,
    virtual_order_batch_fingerprint,
)
from backend.portfolio.kis_virtual_order_boundary import evaluate_virtual_order_boundary
from backend.portfolio.kis_virtual_order_contracts import (
    assert_virtual_order_decision_safe,
)
from backend.portfolio.kis_virtual_order_models import (
    VirtualOrderBoundaryStatus,
    VirtualOrderIntent,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_contracts import (
    assert_simulation_downstream_ready,
)
from backend.portfolio.kis_virtual_order_simulation_persistence_models import (
    StoredVirtualOrderSimulation,
)
from backend.portfolio.models import PortfolioStateSnapshot


class VirtualOrderBatchBuildError(RuntimeError):
    """Raised when a batch cannot be evaluated safely."""


class VirtualOrderBatchBuilder:
    def build_from_intents(
        self,
        intents: list[VirtualOrderIntent],
        portfolio_state: PortfolioStateSnapshot,
        *,
        policy: VirtualOrderBatchPolicy | None = None,
        now: datetime,
    ) -> VirtualOrderBatch:
        return self._build(
            intents,
            portfolio_state,
            policy=policy or VirtualOrderBatchPolicy(),
            now=now,
            source=VirtualOrderBatchSource.P7A_INTENTS,
            review_state=VirtualOrderBatchReviewState.MISSING,
        )

    def build_from_approved_simulations(
        self,
        simulations: list[StoredVirtualOrderSimulation],
        portfolio_state: PortfolioStateSnapshot,
        *,
        policy: VirtualOrderBatchPolicy | None = None,
        now: datetime,
    ) -> VirtualOrderBatch:
        if not simulations:
            raise VirtualOrderBatchBuildError("P7D_EMPTY_SIMULATION_BATCH")
        intents: list[VirtualOrderIntent] = []
        for stored in simulations:
            try:
                assert_simulation_downstream_ready(stored)
            except Exception as exc:
                raise VirtualOrderBatchBuildError(
                    "P7D_P7C_SIMULATION_NOT_READY"
                ) from exc
            run = stored.simulation
            intents.append(
                VirtualOrderIntent(
                    client_intent_ref=f"p7c:{run.simulation_result_id}",
                    symbol=run.symbol,
                    side=run.side,
                    quantity=run.quantity,
                    limit_price_krw=run.limit_price_krw,
                    intended_notional_krw=(run.limit_price_krw * run.quantity),
                )
            )
        return self._build(
            intents,
            portfolio_state,
            policy=policy or VirtualOrderBatchPolicy(),
            now=now,
            source=VirtualOrderBatchSource.P7C_APPROVED_SIMULATIONS,
            review_state=VirtualOrderBatchReviewState.APPROVED,
        )

    def _build(
        self,
        intents: list[VirtualOrderIntent],
        portfolio_state: PortfolioStateSnapshot,
        *,
        policy: VirtualOrderBatchPolicy,
        now: datetime,
        source: VirtualOrderBatchSource,
        review_state: VirtualOrderBatchReviewState,
    ) -> VirtualOrderBatch:
        if not intents:
            raise VirtualOrderBatchBuildError("P7D_EMPTY_INTENT_BATCH")
        if now.tzinfo is None or now.utcoffset() is None:
            raise VirtualOrderBatchBuildError("P7D_TIME_NOT_TIMEZONE_AWARE")

        decisions = [
            evaluate_virtual_order_boundary(
                intent,
                portfolio_state,
                policy=policy.portfolio_policy,
                now=now,
                kis_real_order_enabled=False,
            )
            for intent in intents
        ]
        for decision in decisions:
            assert_virtual_order_decision_safe(decision)

        item_impacts, impact = calculate_virtual_order_batch_impact(
            intents, portfolio_state, policy
        )
        _, replay = calculate_virtual_order_batch_impact(
            intents, portfolio_state, policy
        )
        if impact.impact_fingerprint != replay.impact_fingerprint:
            raise VirtualOrderBatchBuildError("P7D_BATCH_REPLAY_FINGERPRINT_MISMATCH")

        violations = {
            code
            for code in impact.reason_codes
            if code != VirtualOrderBatchReasonCode.BATCH_IMPACT_PASS.value
        }
        if any(
            decision.status is VirtualOrderBoundaryStatus.REJECTED
            for decision in decisions
        ):
            violations.add(VirtualOrderBatchReasonCode.ITEM_BOUNDARY_REJECTED.value)

        if violations:
            status = VirtualOrderBatchStatus.REJECTED
            readiness = VirtualOrderBatchReadiness.NOT_READY
            reasons = sorted(violations)
        else:
            status = VirtualOrderBatchStatus.BLOCKED
            readiness = VirtualOrderBatchReadiness.READY_FOR_SIMULATION
            reasons = sorted(
                {
                    VirtualOrderBatchReasonCode.ORDER_SUBMISSION_DISABLED.value,
                    VirtualOrderBatchReasonCode.BATCH_READY_FOR_SIMULATION.value,
                }
            )

        items = [
            VirtualOrderBatchItem(
                intent=intent,
                boundary_decision=decision,
                impact=item_impact,
            )
            for intent, decision, item_impact in zip(
                intents, decisions, item_impacts, strict=True
            )
        ]
        downstream_ready = (
            status is VirtualOrderBatchStatus.BLOCKED
            and review_state is VirtualOrderBatchReviewState.APPROVED
        )
        payload = {
            "source": source,
            "portfolio_snapshot_id": portfolio_state.snapshot_id,
            "portfolio_output_fingerprint": portfolio_state.output_fingerprint,
            "items": items,
            "policy": policy,
            "impact": impact,
            "status": status,
            "readiness": readiness,
            "reason_codes": reasons,
            "operator_review_state": review_state,
            "downstream_ready": downstream_ready,
            "submitted": False,
            "order_endpoint_called": False,
            "signing_endpoint_called": False,
            "cash_order_endpoint_called": False,
            "oms_submit_attempted": False,
            "live_auto_enabled": False,
            "kis_real_order_enabled": False,
        }
        fingerprint = virtual_order_batch_fingerprint(payload)
        return VirtualOrderBatch(
            batch_id="VOBT-" + fingerprint[:24],
            output_fingerprint=fingerprint,
            evaluated_at=now,
            **payload,
        )
