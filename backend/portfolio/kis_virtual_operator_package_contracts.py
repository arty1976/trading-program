"""P7K source, package, export, and no-submit safety contracts."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from backend.portfolio.kis_virtual_multirun_persistence_contracts import (
    evaluate_multirun_persistence_status,
)
from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunPersistenceStatus,
    StoredMultirunReadiness,
    multirun_metrics_fingerprint,
    multirun_policy_fingerprint,
)
from backend.portfolio.kis_virtual_multirun_readiness_contracts import (
    assert_multirun_readiness_safe,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    KisVirtualOperatorPackage,
    OperatorPackageReadinessSource,
    OperatorPackageStatus,
    kis_virtual_operator_package_fingerprint,
)
from backend.portfolio.kis_virtual_order_models import assert_virtual_order_safe


_FALSE_ONLY_FIELDS = {
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "grants_execution_permission",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
}


class VirtualOperatorPackageContractError(RuntimeError):
    """Raised when a P7K source or output violates the no-submit contract."""


def assert_operator_package_payload_safe(value: Any) -> None:
    try:
        sanitized = _validate_and_strip_false_only(deepcopy(value))
        assert_virtual_order_safe(sanitized)
    except Exception as exc:
        raise VirtualOperatorPackageContractError("P7K_UNSAFE_PAYLOAD") from exc


def assert_operator_package_source_safe(
    source: OperatorPackageReadinessSource,
) -> None:
    try:
        validated = OperatorPackageReadinessSource.model_validate(
            source.model_dump(mode="python")
        )
        assert_multirun_readiness_safe(validated.evidence)
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOperatorPackageContractError("P7K_SOURCE_UNSAFE") from exc
    evidence = source.evidence
    if multirun_policy_fingerprint(evidence) != source.policy_fingerprint:
        raise VirtualOperatorPackageContractError("P7K_POLICY_FINGERPRINT_MISMATCH")
    if multirun_metrics_fingerprint(evidence) != source.metrics_fingerprint:
        raise VirtualOperatorPackageContractError("P7K_METRICS_FINGERPRINT_MISMATCH")
    for review in source.reviews:
        if review.readiness_id != evidence.readiness_id:
            raise VirtualOperatorPackageContractError("P7K_REVIEW_LINEAGE_MISMATCH")
    for revocation in source.revocations:
        if revocation.readiness_id != evidence.readiness_id:
            raise VirtualOperatorPackageContractError("P7K_REVOCATION_LINEAGE_MISMATCH")
    if source.superseded_by and source.superseded_by.old_readiness_id != evidence.readiness_id:
        raise VirtualOperatorPackageContractError("P7K_SUPERSESSION_LINEAGE_MISMATCH")
    expected_status = evaluate_multirun_persistence_status(
        evidence,
        source.reviews,
        revoked=bool(source.revocations),
        superseded=source.superseded_by is not None,
    )
    if source.readiness_status is not expected_status:
        raise VirtualOperatorPackageContractError("P7K_READINESS_STATUS_MISMATCH")
    if source.active_head != (
        not source.revocations and source.superseded_by is None
    ):
        raise VirtualOperatorPackageContractError("P7K_ACTIVE_HEAD_MISMATCH")


def assert_operator_package_safe(package: KisVirtualOperatorPackage) -> None:
    try:
        validated = KisVirtualOperatorPackage.model_validate(
            package.model_dump(mode="python")
        )
        assert_operator_package_payload_safe(validated.model_dump(mode="json"))
    except Exception as exc:
        raise VirtualOperatorPackageContractError("P7K_PACKAGE_UNSAFE") from exc
    if kis_virtual_operator_package_fingerprint(package) != package.output_fingerprint:
        raise VirtualOperatorPackageContractError("P7K_PACKAGE_FINGERPRINT_MISMATCH")


def assert_operator_package_ready(package: KisVirtualOperatorPackage) -> None:
    assert_operator_package_safe(package)
    if package.status is not OperatorPackageStatus.OPERATOR_PACKAGE_READY:
        raise VirtualOperatorPackageContractError("P7K_PACKAGE_NOT_READY")


def source_from_stored_readiness(
    stored: StoredMultirunReadiness,
) -> OperatorPackageReadinessSource:
    return OperatorPackageReadinessSource(
        evidence=stored.evidence,
        readiness_status=stored.readiness_status,
        reviews=stored.reviews,
        revocations=stored.revocations,
        superseded_by=stored.superseded_by,
        policy_fingerprint=stored.policy_fingerprint,
        metrics_fingerprint=stored.metrics_fingerprint,
        active_head=not stored.revocations and stored.superseded_by is None,
    )


def source_from_p7j_export(document: dict[str, Any]) -> OperatorPackageReadinessSource:
    assert_operator_package_payload_safe(document)
    summary = document.get("summary") or {}
    evidence = document.get("readiness_evidence") or document.get("evidence")
    if not isinstance(evidence, dict):
        raise VirtualOperatorPackageContractError("P7K_READINESS_EVIDENCE_REQUIRED")
    source = OperatorPackageReadinessSource(
        evidence=evidence,
        readiness_status=summary.get("readiness_status", document.get("readiness_status")),
        reviews=document.get("reviews") or [],
        revocations=document.get("revocations") or [],
        superseded_by=document.get("superseded_by"),
        policy_fingerprint=document.get("policy_fingerprint"),
        metrics_fingerprint=document.get("metrics_fingerprint"),
        active_head=not (document.get("revocations") or [])
        and document.get("superseded_by") is None,
    )
    assert_operator_package_source_safe(source)
    return source


def export_operator_package_json(package: KisVirtualOperatorPackage) -> dict[str, Any]:
    assert_operator_package_safe(package)
    payload = {
        "schema_version": package.schema_version,
        "kis_virtual_operator_package": package.model_dump(mode="json"),
    }
    assert_operator_package_payload_safe(payload)
    return payload


def render_operator_package_markdown(package: KisVirtualOperatorPackage) -> str:
    export_operator_package_json(package)
    lines = [
        "# KIS Virtual Execution Operator Package",
        "",
        f"- Package: `{package.package_id}`",
        f"- Status: **{package.status.value}**",
        f"- Readiness: `{package.readiness_id}` / {package.readiness_status.value}",
        f"- Approved review: `{package.review_id or 'NONE'}`",
        f"- Active head: {str(package.active_head).lower()}",
        f"- Runs / sessions / strategies / batches: {package.run_count} / "
        f"{package.session_count} / {package.strategy_count} / {package.batch_count}",
        f"- Replay / failure / rollback: {package.replay_parity_rate} / "
        f"{package.failure_rate} / {package.rollback_rate}",
        "- Virtual execution allowed: false",
        "- Order/hashkey/signing/cash-order/OMS allowed: false",
        "- Submitted and endpoint calls: false",
        "- LIVE_AUTO_ENABLED: false",
        "- KIS_REAL_ORDER_ENABLED: false",
        f"- Next step: {package.next_step_recommendation}",
        "",
        "## Risk checklist",
        "",
    ]
    lines.extend(
        f"- `{item.code}`: **{item.status.value}** — {item.evidence}"
        for item in package.risk_checklist
    )
    lines.extend(["", "## Reason codes", ""])
    lines.extend(f"- `{reason}`" for reason in package.reason_codes)
    lines.append("")
    return "\n".join(lines)


def _validate_and_strip_false_only(value: Any) -> Any:
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if key in _FALSE_ONLY_FIELDS:
                if item is not False:
                    raise ValueError(f"P7K_FALSE_ONLY_FIELD:{key}")
                continue
            result[str(key)] = _validate_and_strip_false_only(item)
        return result
    if isinstance(value, list):
        return [_validate_and_strip_false_only(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_validate_and_strip_false_only(item) for item in value)
    return value
