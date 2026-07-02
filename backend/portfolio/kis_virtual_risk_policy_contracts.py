"""P8C source, policy evidence, and operator-safe export contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_live_gate_design_persistence_contracts import (
    assert_live_gate_design_persistable,
    evaluate_live_gate_design_persistence_status,
)
from backend.portfolio.kis_virtual_live_gate_design_persistence_models import (
    LiveGateDesignPersistenceStatus,
    LiveGateDesignReview,
    LiveGateDesignRevocation,
    LiveGateDesignSupersession,
    StoredLiveGateDesign,
    live_gate_design_from_storage_payload,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    KIS_VIRTUAL_RISK_POLICY_SCHEMA_VERSION,
    KisVirtualRiskPolicyEvidence,
    RiskPolicyDesignSource,
    RiskPolicyStatus,
    kis_virtual_risk_policy_fingerprint,
    risk_policy_design_source_fingerprint,
    versioned_risk_policy_fingerprint,
)


class VirtualRiskPolicyContractError(RuntimeError):
    """Raised when P8C source or output violates the no-submit boundary."""


def risk_policy_design_source_from_stored(
    stored: StoredLiveGateDesign,
) -> RiskPolicyDesignSource:
    try:
        canonical = {
            "design_id": stored.evidence.design_id,
            "design_output_fingerprint": stored.evidence.output_fingerprint,
            "design_status": stored.design_status.value,
            "review_ids": sorted(item.review_id for item in stored.reviews),
            "revocation_ids": sorted(
                item.revocation_id for item in stored.revocations
            ),
            "supersession_id": (
                stored.superseded_by.supersession_id
                if stored.superseded_by
                else None
            ),
            "contract_fingerprints": stored.contract_fingerprints,
            "active_head": not stored.revocations and stored.superseded_by is None,
        }
        source = RiskPolicyDesignSource(
            evidence=stored.evidence,
            design_status=stored.design_status,
            reviews=stored.reviews,
            revocations=stored.revocations,
            superseded_by=stored.superseded_by,
            contract_fingerprints=stored.contract_fingerprints,
            active_head=canonical["active_head"],
            source_fingerprint=risk_policy_design_source_fingerprint(canonical),
        )
        assert_risk_policy_design_source_safe(source)
        return source
    except Exception as exc:
        if isinstance(exc, VirtualRiskPolicyContractError):
            raise
        raise VirtualRiskPolicyContractError("P8C_DESIGN_SOURCE_UNSAFE") from exc


def risk_policy_design_source_from_export(
    document: dict[str, Any],
) -> RiskPolicyDesignSource:
    try:
        assert_operator_package_payload_safe(document)
        evidence_payload = document.get("live_gate_design_evidence") or document.get(
            "kis_virtual_live_gate_design"
        )
        if not isinstance(evidence_payload, dict):
            raise ValueError("P8C_DESIGN_EVIDENCE_REQUIRED")
        evidence = live_gate_design_from_storage_payload(evidence_payload)
        summary = document.get("summary") or {}
        design_status = LiveGateDesignPersistenceStatus(
            summary.get("design_status", document.get("design_status"))
        )
        reviews = [
            LiveGateDesignReview.model_validate(item)
            for item in document.get("reviews") or []
        ]
        revocations = [
            LiveGateDesignRevocation.model_validate(item)
            for item in document.get("revocations") or []
        ]
        superseded_payload = document.get("superseded_by")
        superseded_by = (
            LiveGateDesignSupersession.model_validate(superseded_payload)
            if superseded_payload
            else None
        )
        contract_fingerprints = dict(document.get("contract_fingerprints") or {})
        active_head = not revocations and superseded_by is None
        canonical = {
            "design_id": evidence.design_id,
            "design_output_fingerprint": evidence.output_fingerprint,
            "design_status": design_status.value,
            "review_ids": sorted(item.review_id for item in reviews),
            "revocation_ids": sorted(item.revocation_id for item in revocations),
            "supersession_id": (
                superseded_by.supersession_id if superseded_by else None
            ),
            "contract_fingerprints": contract_fingerprints,
            "active_head": active_head,
        }
        source = RiskPolicyDesignSource(
            evidence=evidence,
            design_status=design_status,
            reviews=sorted(reviews, key=lambda item: (item.reviewed_at, item.review_id)),
            revocations=sorted(
                revocations, key=lambda item: (item.revoked_at, item.revocation_id)
            ),
            superseded_by=superseded_by,
            contract_fingerprints=contract_fingerprints,
            active_head=active_head,
            source_fingerprint=risk_policy_design_source_fingerprint(canonical),
        )
        assert_risk_policy_design_source_safe(source)
        return source
    except Exception as exc:
        if isinstance(exc, VirtualRiskPolicyContractError):
            raise
        raise VirtualRiskPolicyContractError("P8C_DESIGN_SOURCE_UNSAFE") from exc


def assert_risk_policy_design_source_safe(source: RiskPolicyDesignSource) -> None:
    try:
        assert_live_gate_design_persistable(
            source.evidence,
            expected_contract_fingerprints=source.contract_fingerprints,
        )
    except Exception as exc:
        raise VirtualRiskPolicyContractError("P8C_DESIGN_SOURCE_UNSAFE") from exc
    for review in source.reviews:
        if review.design_id != source.evidence.design_id:
            raise VirtualRiskPolicyContractError("P8C_REVIEW_LINEAGE_MISMATCH")
    for revocation in source.revocations:
        if revocation.design_id != source.evidence.design_id:
            raise VirtualRiskPolicyContractError("P8C_REVOCATION_LINEAGE_MISMATCH")
    if source.superseded_by and (
        source.superseded_by.old_design_id != source.evidence.design_id
    ):
        raise VirtualRiskPolicyContractError("P8C_SUPERSESSION_LINEAGE_MISMATCH")
    expected = evaluate_live_gate_design_persistence_status(
        source.evidence,
        source.reviews,
        revoked=bool(source.revocations),
        superseded=source.superseded_by is not None,
    )
    if source.design_status is not expected:
        raise VirtualRiskPolicyContractError("P8C_DESIGN_STATUS_MISMATCH")
    if source.active_head != (
        not source.revocations and source.superseded_by is None
    ):
        raise VirtualRiskPolicyContractError("P8C_ACTIVE_HEAD_MISMATCH")
    if risk_policy_design_source_fingerprint(source) != source.source_fingerprint:
        raise VirtualRiskPolicyContractError("P8C_SOURCE_FINGERPRINT_MISMATCH")


def assert_risk_policy_evidence_safe(
    evidence: KisVirtualRiskPolicyEvidence,
) -> None:
    try:
        validated = KisVirtualRiskPolicyEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualRiskPolicyContractError("P8C_RISK_POLICY_UNSAFE") from exc
    if versioned_risk_policy_fingerprint(evidence.policy) != evidence.policy_fingerprint:
        raise VirtualRiskPolicyContractError("P8C_POLICY_FINGERPRINT_MISMATCH")
    if kis_virtual_risk_policy_fingerprint(evidence) != evidence.output_fingerprint:
        raise VirtualRiskPolicyContractError("P8C_OUTPUT_FINGERPRINT_MISMATCH")
    # Imported lazily to keep the builder -> source-contract dependency acyclic.
    from backend.portfolio.kis_virtual_risk_policy_builder import (
        evaluate_risk_policy_fields,
    )

    missing_fields, invalid_fields = evaluate_risk_policy_fields(evidence.policy)
    if missing_fields != evidence.missing_fields:
        raise VirtualRiskPolicyContractError("P8C_MISSING_FIELDS_MISMATCH")
    if invalid_fields != evidence.invalid_fields:
        raise VirtualRiskPolicyContractError("P8C_INVALID_FIELDS_MISMATCH")
    if (
        evidence.design_status is LiveGateDesignPersistenceStatus.FAIL
        or invalid_fields
    ):
        expected_status = RiskPolicyStatus.FAIL
    elif (
        evidence.design_status
        is LiveGateDesignPersistenceStatus.READY_FOR_IMPLEMENTATION
        and not missing_fields
    ):
        expected_status = RiskPolicyStatus.RISK_POLICY_READY
    else:
        expected_status = RiskPolicyStatus.NOT_READY
    if evidence.status is not expected_status:
        raise VirtualRiskPolicyContractError("P8C_STATUS_MISMATCH")


def assert_risk_policy_ready(evidence: KisVirtualRiskPolicyEvidence) -> None:
    assert_risk_policy_evidence_safe(evidence)
    if evidence.status is not RiskPolicyStatus.RISK_POLICY_READY:
        raise VirtualRiskPolicyContractError("P8C_RISK_POLICY_NOT_READY")


def export_risk_policy_json(
    evidence: KisVirtualRiskPolicyEvidence,
) -> dict[str, Any]:
    assert_risk_policy_evidence_safe(evidence)
    payload = {
        "schema_version": KIS_VIRTUAL_RISK_POLICY_SCHEMA_VERSION,
        "kis_virtual_risk_policy": evidence.model_dump(mode="json"),
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_risk_policy_markdown(evidence: KisVirtualRiskPolicyEvidence) -> str:
    export_risk_policy_json(evidence)
    policy = evidence.policy
    lines = [
        "# KIS Virtual Versioned Risk Policy Contract",
        "",
        f"- Risk policy: `{evidence.risk_policy_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Policy version: `{policy.policy_version or 'MISSING'}`",
        f"- Source design: `{evidence.design_id}` / {evidence.design_status.value}",
        f"- Effective from: `{policy.effective_from or 'MISSING'}`",
        f"- Effective until: `{policy.effective_until or 'OPEN'}`",
        "- Policy only: true",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Thresholds",
        "",
        f"- Max order / batch / daily notional (KRW): {policy.max_order_notional_krw} / {policy.max_batch_notional_krw} / {policy.max_daily_notional_krw}",
        f"- Max symbol / sector exposure (%): {policy.max_symbol_exposure_pct} / {policy.max_sector_exposure_pct}",
        f"- Max loss / min cash buffer (KRW): {policy.max_loss_limit_krw} / {policy.min_cash_buffer_krw}",
        f"- Max open orders: {policy.max_open_orders}",
        f"- Price deviation (bps) / stale quote (seconds): {policy.max_price_deviation_bps} / {policy.max_stale_quote_seconds}",
        f"- Allowed market sessions: {', '.join(policy.allowed_market_sessions) or 'NONE'}",
        "",
        "## Validation",
        "",
        f"- Missing fields: {', '.join(evidence.missing_fields) or 'NONE'}",
        f"- Invalid fields: {', '.join(evidence.invalid_fields) or 'NONE'}",
        f"- Reason codes: {', '.join(evidence.reason_codes)}",
        "",
    ]
    return "\n".join(lines)
