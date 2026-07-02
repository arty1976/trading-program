"""P8G source, exit-evaluation, and operator-safe export contracts."""

from __future__ import annotations

from typing import Any

from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_payload_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_contracts import (
    active_risk_policy_source_from_export,
    assert_active_risk_policy_source_safe,
)
from backend.portfolio.kis_virtual_pretrade_risk_models import ActiveRiskPolicySource
from backend.portfolio.kis_virtual_exit_policy_models import (
    KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION,
    ExitEvaluationStatus,
    ExitPolicyBuildResult,
    ExitPolicyBuildStatus,
    KisVirtualExitEvaluationEvidence,
    exit_policy_build_fingerprint,
    kis_virtual_exit_evaluation_fingerprint,
    versioned_exit_policy_fingerprint,
)


class VirtualExitPolicyContractError(RuntimeError):
    """Raised when P8G source or evidence violates the no-submit boundary."""


def exit_parent_policy_source_from_export(
    document: dict[str, Any],
) -> ActiveRiskPolicySource:
    try:
        source = active_risk_policy_source_from_export(document)
        assert_active_risk_policy_source_safe(source)
        return source
    except Exception as exc:
        raise VirtualExitPolicyContractError("P8G_PARENT_POLICY_SOURCE_UNSAFE") from exc


def assert_exit_policy_build_safe(policy: ExitPolicyBuildResult) -> None:
    try:
        validated = ExitPolicyBuildResult.model_validate(policy.model_dump(mode="python"))
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualExitPolicyContractError("P8G_EXIT_POLICY_UNSAFE") from exc
    if versioned_exit_policy_fingerprint(policy.policy) != policy.policy_fingerprint:
        raise VirtualExitPolicyContractError("P8G_POLICY_FINGERPRINT_MISMATCH")
    if exit_policy_build_fingerprint(policy) != policy.output_fingerprint:
        raise VirtualExitPolicyContractError("P8G_POLICY_OUTPUT_FINGERPRINT_MISMATCH")
    from backend.portfolio.kis_virtual_exit_policy_builder import (
        evaluate_exit_policy_fields,
    )

    missing, invalid = evaluate_exit_policy_fields(policy.policy)
    if missing != policy.missing_fields or invalid != policy.invalid_fields:
        raise VirtualExitPolicyContractError("P8G_POLICY_FIELD_AUDIT_MISMATCH")
    expected = (
        ExitPolicyBuildStatus.FAIL
        if invalid
        else ExitPolicyBuildStatus.NOT_READY
        if missing
        else ExitPolicyBuildStatus.READY
    )
    if policy.status is not expected:
        raise VirtualExitPolicyContractError("P8G_POLICY_STATUS_MISMATCH")


def assert_exit_evaluation_safe(
    evidence: KisVirtualExitEvaluationEvidence,
) -> None:
    try:
        validated = KisVirtualExitEvaluationEvidence.model_validate(
            evidence.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
        assert_exit_policy_build_safe(validated.exit_policy)
    except Exception as exc:
        if isinstance(exc, VirtualExitPolicyContractError):
            raise
        raise VirtualExitPolicyContractError("P8G_EXIT_EVALUATION_UNSAFE") from exc
    if kis_virtual_exit_evaluation_fingerprint(evidence) != evidence.output_fingerprint:
        raise VirtualExitPolicyContractError("P8G_OUTPUT_FINGERPRINT_MISMATCH")


def assert_exit_evaluation_actionable(
    evidence: KisVirtualExitEvaluationEvidence,
) -> None:
    assert_exit_evaluation_safe(evidence)
    if evidence.status not in (
        ExitEvaluationStatus.EXIT_TRIGGERED,
        ExitEvaluationStatus.HOLD,
    ):
        raise VirtualExitPolicyContractError("P8G_EXIT_EVALUATION_NOT_READY")


def export_exit_evaluation_json(
    evidence: KisVirtualExitEvaluationEvidence,
) -> dict[str, Any]:
    assert_exit_evaluation_safe(evidence)
    payload = {
        "schema_version": KIS_VIRTUAL_EXIT_POLICY_SCHEMA_VERSION,
        "kis_virtual_exit_evaluation": evidence.model_dump(mode="json"),
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_exit_evaluation_markdown(
    evidence: KisVirtualExitEvaluationEvidence,
) -> str:
    export_exit_evaluation_json(evidence)
    lines = [
        "# KIS Virtual Exit Policy Evaluation",
        "",
        f"- Evaluation: `{evidence.exit_evaluation_id}`",
        f"- Status: **{evidence.status.value}**",
        f"- Parent risk policy: `{evidence.parent_policy_id}` / `{evidence.parent_policy_version}`",
        f"- Exit policy: `{evidence.exit_policy.exit_policy_id}` / `{evidence.exit_policy.policy.policy_version or 'MISSING'}`",
        f"- Positions / SELL intent candidates: {len(evidence.position_snapshots)} / {len(evidence.sell_intent_candidates)}",
        "- Evaluation only: true",
        "- EXIT_TRIGGERED grants order permission: false",
        "- Virtual execution allowed: false",
        "- Order submission allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        "",
        "## Position evaluations",
        "",
    ]
    lines.extend(
        f"- {item.symbol or 'UNKNOWN'}: {item.status.value}; primary={item.primary_trigger.value if item.primary_trigger else 'NONE'}; triggers={','.join(trigger.value for trigger in item.triggers) or 'NONE'}"
        for item in evidence.evaluations
    )
    lines.extend(
        ["", "## Reason codes", "", f"- {', '.join(evidence.reason_codes)}", ""]
    )
    return "\n".join(lines)


export_exit_policy_json = export_exit_evaluation_json
render_exit_policy_markdown = render_exit_evaluation_markdown
