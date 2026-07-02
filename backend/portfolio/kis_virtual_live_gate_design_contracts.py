"""P8A source, no-submit design, and operator-safe export contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_live_gate_design_models import (
    KisVirtualLiveGateDesignEvidence,
    LiveGateDesignStatus,
    kis_virtual_live_gate_design_fingerprint,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
    assert_operator_package_safe,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    KisVirtualOperatorPackage,
)


class VirtualLiveGateDesignContractError(RuntimeError):
    """Raised when P8A input or output violates the design-only boundary."""


def operator_package_from_export(document: dict[str, Any]) -> KisVirtualOperatorPackage:
    try:
        assert_operator_package_payload_safe(document)
        payload = document.get("kis_virtual_operator_package") or document.get(
            "operator_package"
        )
        package = KisVirtualOperatorPackage.model_validate(payload)
        assert_operator_package_safe(package)
        return package
    except Exception as exc:
        raise VirtualLiveGateDesignContractError(
            "P8A_OPERATOR_PACKAGE_UNSAFE"
        ) from exc


def assert_live_gate_design_safe(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> None:
    try:
        validated = KisVirtualLiveGateDesignEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualLiveGateDesignContractError("P8A_DESIGN_UNSAFE") from exc
    if (
        kis_virtual_live_gate_design_fingerprint(evidence)
        != evidence.output_fingerprint
    ):
        raise VirtualLiveGateDesignContractError("P8A_DESIGN_FINGERPRINT_MISMATCH")


def assert_live_gate_design_ready(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> None:
    assert_live_gate_design_safe(evidence)
    if evidence.status is not LiveGateDesignStatus.DESIGN_READY:
        raise VirtualLiveGateDesignContractError("P8A_DESIGN_NOT_READY")


def export_live_gate_design_json(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> dict[str, Any]:
    assert_live_gate_design_safe(evidence)
    payload = {
        "schema_version": evidence.schema_version,
        "kis_virtual_live_gate_design": evidence.model_dump(mode="json"),
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_live_gate_design_markdown(
    evidence: KisVirtualLiveGateDesignEvidence,
) -> str:
    export_live_gate_design_json(evidence)
    contracts = (
        ("Risk policy", evidence.risk_policy_contract.status.value),
        ("OMS boundary", evidence.oms_boundary_contract.status.value),
        ("Live gate", evidence.live_gate_contract.status.value),
        ("Reconciliation", evidence.reconciliation_contract.status.value),
        ("Operator approval", evidence.operator_approval_contract.status.value),
        ("Kill switch", evidence.kill_switch_contract.status.value),
        ("Audit log", evidence.audit_log_contract.status.value),
        ("Rollback", evidence.rollback_contract.status.value),
    )
    lines = [
        "# KIS Virtual Risk / OMS / Live-Gate Design Contract",
        "",
        f"- Design: `{evidence.design_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Operator package: `{evidence.operator_package_id}`",
        f"- Readiness: `{evidence.readiness_id}`",
        f"- Package fingerprint: `{evidence.package_fingerprint}`",
        "- Design only: true",
        "- Virtual execution allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Contract status",
        "",
    ]
    lines.extend(f"- {name}: **{status}**" for name, status in contracts)
    lines.extend(["", "## Missing risk checks", ""])
    lines.extend(
        [f"- `{item}`" for item in evidence.risk_policy_contract.missing_checks]
        or ["- None."]
    )
    lines.extend(["", "## Next implementation steps", ""])
    lines.extend(f"- `{item}`" for item in evidence.next_implementation_steps)
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{item}`" for item in evidence.reason_codes)
    lines.append("")
    return "\n".join(lines)
