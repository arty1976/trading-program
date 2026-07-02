"""P8E source, evidence, and operator-safe export contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_risk_policy_models import (
    VersionedRiskPolicyContract,
)
from backend.portfolio.kis_virtual_risk_policy_persistence_models import (
    RiskPolicyPersistenceStatus,
    StoredRiskPolicy,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import (
    KIS_VIRTUAL_PRETRADE_RISK_SCHEMA_VERSION,
    ActiveRiskPolicySource,
    KisVirtualPretradeRiskEvidence,
    PretradeRiskStatus,
    active_risk_policy_source_fingerprint,
    kis_virtual_pretrade_risk_fingerprint,
)


class VirtualPretradeRiskContractError(RuntimeError):
    """Raised when a P8E source or output violates the no-submit boundary."""


def active_risk_policy_source_from_stored(
    stored: StoredRiskPolicy,
) -> ActiveRiskPolicySource:
    try:
        evidence = stored.evidence
        canonical = {
            "policy_id": evidence.risk_policy_id,
            "policy_version": evidence.policy.policy_version,
            "lifecycle_status": stored.policy_status.value,
            "effective_from": evidence.policy.effective_from,
            "effective_until": evidence.policy.effective_until,
            "policy": evidence.policy.model_dump(mode="python"),
            "output_fingerprint": evidence.output_fingerprint,
        }
        source = ActiveRiskPolicySource(
            policy_id=evidence.risk_policy_id,
            policy_version=evidence.policy.policy_version,
            lifecycle_status=stored.policy_status,
            effective_from=evidence.policy.effective_from,
            effective_until=evidence.policy.effective_until,
            policy=evidence.policy,
            output_fingerprint=evidence.output_fingerprint,
            source_fingerprint=active_risk_policy_source_fingerprint(canonical),
        )
        assert_active_risk_policy_source_safe(source)
        return source
    except Exception as exc:
        if isinstance(exc, VirtualPretradeRiskContractError):
            raise
        raise VirtualPretradeRiskContractError("P8E_POLICY_SOURCE_UNSAFE") from exc


def active_risk_policy_source_from_export(
    document: dict[str, Any],
) -> ActiveRiskPolicySource:
    try:
        assert_operator_package_payload_safe(document)
        evidence_payload = document.get("risk_policy_evidence") or document.get(
            "kis_virtual_risk_policy"
        )
        if not isinstance(evidence_payload, dict):
            raise ValueError("P8E_POLICY_EVIDENCE_REQUIRED")
        summary = document.get("summary") or {}
        lifecycle_status = RiskPolicyPersistenceStatus(
            summary.get("policy_status", document.get("policy_status"))
        )
        policy = VersionedRiskPolicyContract.model_validate(
            evidence_payload["policy"]
        )
        canonical = {
            "policy_id": evidence_payload["risk_policy_id"],
            "policy_version": policy.policy_version,
            "lifecycle_status": lifecycle_status.value,
            "effective_from": policy.effective_from,
            "effective_until": policy.effective_until,
            "policy": policy.model_dump(mode="python"),
            "output_fingerprint": evidence_payload["output_fingerprint"],
        }
        source = ActiveRiskPolicySource(
            policy_id=evidence_payload["risk_policy_id"],
            policy_version=policy.policy_version,
            lifecycle_status=lifecycle_status,
            effective_from=policy.effective_from,
            effective_until=policy.effective_until,
            policy=policy,
            output_fingerprint=evidence_payload["output_fingerprint"],
            source_fingerprint=active_risk_policy_source_fingerprint(canonical),
        )
        assert_active_risk_policy_source_safe(source)
        return source
    except Exception as exc:
        if isinstance(exc, VirtualPretradeRiskContractError):
            raise
        raise VirtualPretradeRiskContractError("P8E_POLICY_SOURCE_UNSAFE") from exc


def assert_active_risk_policy_source_safe(source: ActiveRiskPolicySource) -> None:
    try:
        validated = ActiveRiskPolicySource.model_validate(
            source.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualPretradeRiskContractError("P8E_POLICY_SOURCE_UNSAFE") from exc
    if active_risk_policy_source_fingerprint(source) != source.source_fingerprint:
        raise VirtualPretradeRiskContractError("P8E_SOURCE_FINGERPRINT_MISMATCH")
    if source.lifecycle_status is not RiskPolicyPersistenceStatus.ACTIVE_READY_CANDIDATE:
        raise VirtualPretradeRiskContractError("P8E_POLICY_NOT_ACTIVE")


def assert_pretrade_risk_evidence_safe(
    evidence: KisVirtualPretradeRiskEvidence,
) -> None:
    try:
        validated = KisVirtualPretradeRiskEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualPretradeRiskContractError("P8E_PRETRADE_RISK_UNSAFE") from exc
    if (
        kis_virtual_pretrade_risk_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise VirtualPretradeRiskContractError("P8E_OUTPUT_FINGERPRINT_MISMATCH")


def assert_pretrade_risk_pass(evidence: KisVirtualPretradeRiskEvidence) -> None:
    assert_pretrade_risk_evidence_safe(evidence)
    if evidence.status is not PretradeRiskStatus.RISK_PASS:
        raise VirtualPretradeRiskContractError("P8E_PRETRADE_RISK_NOT_PASS")


def export_pretrade_risk_json(
    evidence: KisVirtualPretradeRiskEvidence,
) -> dict[str, Any]:
    assert_pretrade_risk_evidence_safe(evidence)
    payload = {
        "schema_version": KIS_VIRTUAL_PRETRADE_RISK_SCHEMA_VERSION,
        "kis_virtual_pretrade_risk": evidence.model_dump(mode="json"),
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_pretrade_risk_markdown(
    evidence: KisVirtualPretradeRiskEvidence,
) -> str:
    export_pretrade_risk_json(evidence)
    lines = [
        "# KIS Virtual Pre-Trade Risk Evaluation",
        "",
        f"- Evaluation: `{evidence.pretrade_risk_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Policy: `{evidence.policy_id}` / version `{evidence.policy_version}`",
        f"- Candidate drafts: {len(evidence.candidates)}",
        f"- Batch notional (KRW): {evidence.batch_notional_krw}",
        "- Evaluation only: true",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Check results",
        "",
    ]
    lines.extend(
        f"- {item.check_name}: evaluated={str(item.evaluated).lower()}, "
        f"passed={str(item.passed).lower()} ({item.reason_code})"
        for item in evidence.check_results
    )
    lines.extend(
        [
            "",
            "## Reason codes",
            "",
            f"- {', '.join(evidence.reason_codes)}",
            "",
        ]
    )
    if evidence.missing_context:
        lines.extend(
            ["## Missing context", "", f"- {', '.join(evidence.missing_context)}", ""]
        )
    return "\n".join(lines)
