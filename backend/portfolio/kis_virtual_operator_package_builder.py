"""P7K deterministic operator package and no-submit envelope builder."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from backend.portfolio.kis_virtual_multirun_persistence_models import (
    MultirunPersistenceStatus,
    MultirunReviewDecision,
)
from backend.portfolio.kis_virtual_multirun_readiness_models import (
    MultirunReadinessStatus,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_source_safe,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    KisVirtualOperatorPackage,
    NoSubmitAuthorizationEnvelope,
    OperatorPackageReadinessSource,
    OperatorPackageStatus,
    OperatorRiskChecklistItem,
    RiskChecklistStatus,
    VirtualOperatorPackagePolicy,
    kis_virtual_operator_package_fingerprint,
    no_submit_authorization_fingerprint,
    operator_package_policy_fingerprint,
)


class VirtualOperatorPackageBuildError(RuntimeError):
    """Raised when a P7K source cannot be safely packaged."""


def build_virtual_operator_package(
    source: OperatorPackageReadinessSource,
    *,
    policy: VirtualOperatorPackagePolicy | None = None,
    now: datetime,
) -> KisVirtualOperatorPackage:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualOperatorPackageBuildError("P7K_TIME_NOT_AWARE")
    try:
        assert_operator_package_source_safe(source)
    except Exception as exc:
        raise VirtualOperatorPackageBuildError("P7K_SOURCE_INVALID") from exc

    effective_policy = policy or VirtualOperatorPackagePolicy()
    metrics = source.evidence.metrics
    approved = sorted(
        (
            review
            for review in source.reviews
            if review.decision is MultirunReviewDecision.APPROVED
        ),
        key=lambda review: (review.reviewed_at, review.review_id),
    )
    review_id = approved[-1].review_id if approved else None

    checks = [
        _check("P7K_ACTIVE_HEAD_CONFIRMED", source.active_head, "P7J evidence is the active head"),
        _check(
            "P7K_P7J_READY_CONFIRMED",
            source.readiness_status
            is MultirunPersistenceStatus.READY_FOR_OPERATOR_VIRTUAL_EXECUTION_REVIEW,
            f"P7J lifecycle status={source.readiness_status.value}",
        ),
        _check("P7K_OPERATOR_APPROVAL_PRESENT", review_id is not None, f"approved review={review_id or 'NONE'}"),
        _check(
            "P7K_P7I_REVIEW_READY_CONFIRMED",
            source.evidence.status
            is MultirunReadinessStatus.VIRTUAL_EXECUTION_REVIEW_READY,
            f"P7I status={source.evidence.status.value}",
        ),
        _check(
            "P7K_MIN_RUN_COUNT_MET",
            metrics.run_count >= effective_policy.min_run_count,
            f"run_count={metrics.run_count}, required={effective_policy.min_run_count}",
        ),
        _check(
            "P7K_REPLAY_PARITY_CONFIRMED",
            metrics.replay_parity_rate
            == effective_policy.required_replay_parity_rate,
            f"replay_parity_rate={metrics.replay_parity_rate}",
        ),
        _check(
            "P7K_FAILURE_RATE_CONFIRMED",
            metrics.failure_rate <= effective_policy.max_failure_rate,
            f"failure_rate={metrics.failure_rate}",
        ),
        _check(
            "P7K_ROLLBACK_RATE_CONFIRMED",
            metrics.rollback_rate <= effective_policy.max_rollback_rate,
            f"rollback_rate={metrics.rollback_rate}",
        ),
        _check(
            "P7K_POLICY_FINGERPRINT_CONFIRMED",
            effective_policy.expected_policy_fingerprint in (None, source.policy_fingerprint),
            f"policy_fingerprint={source.policy_fingerprint}",
        ),
        _check(
            "P7K_METRICS_FINGERPRINT_CONFIRMED",
            effective_policy.expected_metrics_fingerprint in (None, source.metrics_fingerprint),
            f"metrics_fingerprint={source.metrics_fingerprint}",
        ),
        _check(
            "P7K_READINESS_FINGERPRINT_CONFIRMED",
            effective_policy.expected_readiness_fingerprint
            in (None, source.evidence.output_fingerprint),
            f"readiness_fingerprint={source.evidence.output_fingerprint}",
        ),
        _check("P7K_NO_REVOCATION", not source.revocations, "revocation count is zero"),
        _check("P7K_NOT_SUPERSEDED", source.superseded_by is None, "no successor evidence is recorded"),
        _check("P7K_NO_SUBMIT_BOUNDARY_CLOSED", True, "all execution permissions and endpoint flags remain false"),
    ]
    policy_mismatch = any(
        item.status is RiskChecklistStatus.FAIL
        for item in checks
        if item.code
        in {
            "P7K_POLICY_FINGERPRINT_CONFIRMED",
            "P7K_METRICS_FINGERPRINT_CONFIRMED",
            "P7K_READINESS_FINGERPRINT_CONFIRMED",
        }
    )
    lifecycle_fail = source.readiness_status is MultirunPersistenceStatus.FAIL
    if policy_mismatch or lifecycle_fail:
        status = OperatorPackageStatus.FAIL
    elif all(item.status is RiskChecklistStatus.PASS for item in checks):
        status = OperatorPackageStatus.OPERATOR_PACKAGE_READY
    else:
        status = OperatorPackageStatus.NOT_ELIGIBLE

    package_policy_fingerprint = operator_package_policy_fingerprint(effective_policy)
    envelope_payload = {
        "authorization_type": "ONE_TIME_OPERATOR_REVIEW_PACKAGE",
        "review_use_limit": 1,
        "readiness_id": source.evidence.readiness_id,
        "review_id": review_id,
        "readiness_fingerprint": source.evidence.output_fingerprint,
        "policy_fingerprint": source.policy_fingerprint,
        "metrics_fingerprint": source.metrics_fingerprint,
        "package_policy_fingerprint": package_policy_fingerprint,
        "source_status": status.value,
        "grants_execution_permission": False,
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
    # Lineage fields participate in the reference without being exposed as
    # unsupported envelope fields.
    reference = no_submit_authorization_fingerprint(envelope_payload)
    envelope = NoSubmitAuthorizationEnvelope(
        authorization_reference="VOA-" + reference[:24],
        **envelope_payload,
    )

    reasons = ["P7K_NO_SUBMIT_REVIEW_PACKAGE_ONLY"]
    reasons.extend(item.code for item in checks if item.status is RiskChecklistStatus.FAIL)
    if status is OperatorPackageStatus.OPERATOR_PACKAGE_READY:
        reasons.append("P7K_OPERATOR_PACKAGE_CRITERIA_PASS")
    payload = {
        "status": status.value,
        "readiness_id": source.evidence.readiness_id,
        "readiness_status": source.readiness_status.value,
        "review_id": review_id,
        "active_head": source.active_head,
        "run_count": metrics.run_count,
        "session_count": metrics.session_count,
        "strategy_count": metrics.strategy_count,
        "batch_count": metrics.batch_count,
        "replay_parity_rate": metrics.replay_parity_rate,
        "failure_rate": metrics.failure_rate,
        "rollback_rate": metrics.rollback_rate,
        "cumulative_pnl_proxy_krw": metrics.cumulative_pnl_proxy_krw,
        "max_single_run_loss_krw": metrics.max_single_run_loss_krw,
        "policy_fingerprint": source.policy_fingerprint,
        "metrics_fingerprint": source.metrics_fingerprint,
        "readiness_fingerprint": source.evidence.output_fingerprint,
        "package_policy_fingerprint": package_policy_fingerprint,
        "risk_checklist": sorted(checks, key=lambda item: item.code),
        "authorization_envelope": envelope,
        "reason_codes": sorted(set(reasons)),
        "next_step_recommendation": "P8A_RISK_OMS_LIVE_GATE_DESIGN_ONLY",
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
    fingerprint = kis_virtual_operator_package_fingerprint(payload)
    return KisVirtualOperatorPackage(
        package_id="VOP-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _check(code: str, passed: bool, evidence: str) -> OperatorRiskChecklistItem:
    return OperatorRiskChecklistItem(
        code=code,
        status=RiskChecklistStatus.PASS if passed else RiskChecklistStatus.FAIL,
        evidence=evidence,
    )
