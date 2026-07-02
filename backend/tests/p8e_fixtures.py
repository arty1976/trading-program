from __future__ import annotations

from decimal import Decimal

from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
)
from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    export_pretrade_risk_json,
)
from backend.portfolio.kis_virtual_pretrade_risk_evaluator import (
    evaluate_pretrade_risk,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    ActiveRiskPolicySource,
    CandidateOrderDraft,
    RiskEvaluationContext,
    active_risk_policy_source_fingerprint,
    candidate_order_draft_fingerprint,
)
from backend.tests.p8d_fixtures import P8D_NOW, ready_policy_evidence


P8E_NOW = P8D_NOW


def active_policy_source(
    *,
    lifecycle_status: RiskPolicyPersistenceStatus = (
        RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE
    ),
    **policy_updates,
) -> ActiveRiskPolicySource:
    evidence = ready_policy_evidence(**policy_updates)
    policy = evidence.policy
    canonical = {
        "policy_id": evidence.risk_policy_id,
        "policy_version": policy.policy_version,
        "lifecycle_status": lifecycle_status.value,
        "effective_from": policy.effective_from,
        "effective_until": policy.effective_until,
        "policy": policy.model_dump(mode="python"),
        "output_fingerprint": evidence.output_fingerprint,
    }
    return ActiveRiskPolicySource(
        policy_id=evidence.risk_policy_id,
        policy_version=policy.policy_version,
        lifecycle_status=lifecycle_status,
        effective_from=policy.effective_from,
        effective_until=policy.effective_until,
        policy=policy,
        output_fingerprint=evidence.output_fingerprint,
        source_fingerprint=active_risk_policy_source_fingerprint(canonical),
    )


def candidate_draft(**overrides) -> CandidateOrderDraft:
    quantity = overrides.pop("quantity", 10)
    limit_price = Decimal(str(overrides.pop("limit_price_krw", "70000")))
    payload = {
        "internal_order_id": overrides.pop("internal_order_id", "IOD-1"),
        "client_intent_ref": overrides.pop("client_intent_ref", "intent-1"),
        "symbol": overrides.pop("symbol", "005930"),
        "side": overrides.pop("side", "BUY"),
        "quantity": quantity,
        "limit_price_krw": format(limit_price, "f"),
        "notional_krw": overrides.pop(
            "notional_krw", format(limit_price * quantity, "f")
        ),
        "sector": overrides.pop("sector", "SEMICONDUCTOR"),
        "strategy_id": overrides.pop("strategy_id", "momentum"),
    }
    payload.update(overrides)
    payload["draft_fingerprint"] = candidate_order_draft_fingerprint(payload)
    return CandidateOrderDraft.model_validate(payload)


def passing_context(**overrides) -> RiskEvaluationContext:
    payload = {
        "now": P8E_NOW,
        "market_session": "KRX_REGULAR",
        "quote_timestamp": P8E_NOW,
        "quote_price_krw": "70000",
        "upper_price_limit_krw": "90000",
        "lower_price_limit_krw": "50000",
        "trading_halt_flag": False,
        "kill_switch_active": False,
        "available_cash_krw": "100000000",
        "holdings_by_symbol": {"005930": 100},
        "current_symbol_exposure_pct": "1",
        "current_sector_exposure_pct": "2",
        "open_order_count": 0,
        "pending_order_symbols": [],
        "duplicate_order_refs": [],
        "daily_notional_used_krw": "0",
        "realized_loss_today_krw": "0",
    }
    payload.update(overrides)
    return RiskEvaluationContext.model_validate(payload)


def evaluate(source=None, candidates=None, context=None, *, now=P8E_NOW):
    source = source if source is not None else active_policy_source()
    candidates = candidates if candidates is not None else [candidate_draft()]
    context = context if context is not None else passing_context()
    return evaluate_pretrade_risk(source, candidates, context, now=now)


def evaluate_document(**overrides):
    return export_pretrade_risk_json(evaluate(**overrides))


def active_policy_export_document(
    *, policy_status: str = "ACTIVE_READY_CANDIDATE", **policy_updates
) -> dict:
    """A P8D-style operator-safe review export used as P8E policy input."""
    evidence = ready_policy_evidence(**policy_updates)
    return {
        "schema_version": "p8d.v1",
        "summary": {
            "policy_id": evidence.risk_policy_id,
            "policy_version": evidence.policy.policy_version,
            "policy_status": policy_status,
        },
        "risk_policy_evidence": evidence.model_dump(mode="json"),
        "policy_only": True,
        "order_submission_allowed": False,
    }
