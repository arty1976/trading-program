"""P8C deterministic versioned pre-trade risk policy builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
    StoredLiveGateDesign,
)
from backend.portfolio.kis_virtual_risk_policy_contracts import (
    assert_risk_policy_design_source_safe,
    risk_policy_design_source_from_stored,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    RISK_POLICY_NUMERIC_FIELDS,
    RISK_POLICY_REQUIRED_CHECK_FIELDS,
    RISK_POLICY_REQUIRED_FIELDS,
    KisVirtualRiskPolicyEvidence,
    NoSubmitRiskPolicyStatus,
    RiskPolicyDesignSource,
    RiskPolicyStatus,
    VersionedRiskPolicyContract,
    kis_virtual_risk_policy_fingerprint,
    versioned_risk_policy_fingerprint,
)


class VirtualRiskPolicyBuildError(RuntimeError):
    """Raised when P8C cannot produce trustworthy policy evidence."""


def build_versioned_risk_policy(
    source: RiskPolicyDesignSource | StoredLiveGateDesign,
    policy: VersionedRiskPolicyContract | dict,
    *,
    now: datetime,
) -> KisVirtualRiskPolicyEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualRiskPolicyBuildError("P8C_TIME_NOT_AWARE")
    try:
        if isinstance(source, StoredLiveGateDesign):
            source = risk_policy_design_source_from_stored(source)
        assert_risk_policy_design_source_safe(source)
        effective_policy = VersionedRiskPolicyContract.model_validate(policy)
    except Exception as exc:
        raise VirtualRiskPolicyBuildError("P8C_INPUT_UNSAFE") from exc

    missing_fields, invalid_fields = evaluate_risk_policy_fields(effective_policy)
    reasons = ["P8C_POLICY_ONLY_NO_SUBMIT"]
    if missing_fields:
        reasons.extend(f"P8C_{field}_MISSING" for field in missing_fields)
    if invalid_fields:
        reasons.extend(f"P8C_{field}_INVALID" for field in invalid_fields)

    source_ready = (
        source.design_status
        is LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION
        and source.active_head
    )
    if not source_ready:
        reasons.append(f"P8C_DESIGN_{source.design_status.value}")
    if source.design_status is LiveGateDesignPersistenceStatus.FAIL or invalid_fields:
        status = RiskPolicyStatus.FAIL
    elif source_ready and not missing_fields:
        status = RiskPolicyStatus.RISK_POLICY_READY
        reasons.append("P8C_VERSIONED_RISK_POLICY_COMPLETE")
    else:
        status = RiskPolicyStatus.NOT_READY

    payload = {
        "status": status.value,
        "design_id": source.evidence.design_id,
        "design_status": source.design_status.value,
        "design_output_fingerprint": source.evidence.output_fingerprint,
        "design_source_fingerprint": source.source_fingerprint,
        "policy": effective_policy,
        "policy_fingerprint": versioned_risk_policy_fingerprint(effective_policy),
        "missing_fields": missing_fields,
        "invalid_fields": invalid_fields,
        "reason_codes": sorted(set(reasons)),
        "no_submit_status": NoSubmitRiskPolicyStatus(),
        "next_step_recommendation": "P8D_RISK_POLICY_PERSISTENCE_REVIEW_ONLY",
        "network_calls": 0,
        "virtual_execution_allowed": False,
        "order_submission_allowed": False,
        "hashkey_allowed": False,
        "signing_allowed": False,
        "cash_order_allowed": False,
        "oms_submit_allowed": False,
        "submitted": False,
        "order_endpoint_called": False,
        "signing_endpoint_called": False,
        "cash_order_endpoint_called": False,
        "oms_submit_attempted": False,
        "live_auto_enabled": False,
        "kis_real_order_enabled": False,
    }
    fingerprint = kis_virtual_risk_policy_fingerprint(payload)
    return KisVirtualRiskPolicyEvidence(
        risk_policy_id="VRP-" + fingerprint[:24],
        generated_at=now,
        output_fingerprint=fingerprint,
        **payload,
    )


def evaluate_risk_policy_fields(
    policy: VersionedRiskPolicyContract,
) -> tuple[list[str], list[str]]:
    missing: set[str] = set()
    invalid: set[str] = set()
    for field in RISK_POLICY_REQUIRED_FIELDS:
        value = getattr(policy, field)
        if value is None:
            missing.add(field)
    if not policy.allowed_market_sessions:
        missing.add("allowed_market_sessions")
    for field in RISK_POLICY_REQUIRED_CHECK_FIELDS:
        if getattr(policy, field) is not True:
            missing.add(field)

    for field in RISK_POLICY_NUMERIC_FIELDS:
        value = getattr(policy, field)
        if value is not None and Decimal(value) <= 0:
            invalid.add(field)
    for field in ("max_symbol_exposure_pct", "max_sector_exposure_pct"):
        value = getattr(policy, field)
        if value is not None and Decimal(value) > 100:
            invalid.add(field)
    if policy.max_price_deviation_bps is not None and (
        policy.max_price_deviation_bps > 10_000
    ):
        invalid.add("max_price_deviation_bps")

    if policy.effective_from is not None and (
        policy.effective_from.tzinfo is None
        or policy.effective_from.utcoffset() is None
    ):
        invalid.add("effective_from")
    if policy.effective_until is not None:
        if (
            policy.effective_until.tzinfo is None
            or policy.effective_until.utcoffset() is None
        ):
            invalid.add("effective_until")
        elif (
            policy.effective_from is not None
            and policy.effective_from.tzinfo is not None
            and policy.effective_until <= policy.effective_from
        ):
            invalid.add("effective_until")
    return (
        sorted(item.upper() for item in missing),
        sorted(item.upper() for item in invalid),
    )


build_kis_virtual_risk_policy = build_versioned_risk_policy
