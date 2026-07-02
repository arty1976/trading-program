"""P8A deterministic risk/OMS/live-gate design contract builder."""

from __future__ import annotations

from datetime import datetime

from backend.portfolio.kis_virtual_live_gate_design_models import (
    REQUIRED_RISK_CHECKS,
    AuditLogDesignContract,
    DesignContractStatus,
    KisVirtualLiveGateDesignEvidence,
    KillSwitchDesignContract,
    LiveGateDesignContract,
    LiveGateDesignPolicy,
    LiveGateDesignStatus,
    NoSubmitDesignStatus,
    OmsBoundaryDesignContract,
    OmsDesignState,
    OperatorApprovalDesignContract,
    ReconciliationDesignContract,
    RiskPolicyDesignContract,
    RollbackDesignContract,
    kis_virtual_live_gate_design_fingerprint,
    live_gate_design_policy_fingerprint,
)
from backend.portfolio.kis_virtual_operator_package_contracts import (
    assert_operator_package_safe,
)
from backend.portfolio.kis_virtual_operator_package_models import (
    KisVirtualOperatorPackage,
    OperatorPackageStatus,
)


_REQUIRED_OMS_STATES = (
    OmsDesignState.CREATED,
    OmsDesignState.RISK_CHECKED,
    OmsDesignState.APPROVED_FOR_SUBMISSION,
)
_FORBIDDEN_OMS_STATES = (
    OmsDesignState.SUBMITTED,
    OmsDesignState.ACKNOWLEDGED,
    OmsDesignState.FILLED,
)


class VirtualLiveGateDesignBuildError(RuntimeError):
    """Raised when P8A cannot safely evaluate its design-only source."""


def build_virtual_live_gate_design(
    package: KisVirtualOperatorPackage,
    *,
    policy: LiveGateDesignPolicy | None = None,
    now: datetime,
) -> KisVirtualLiveGateDesignEvidence:
    if now.tzinfo is None or now.utcoffset() is None:
        raise VirtualLiveGateDesignBuildError("P8A_TIME_NOT_AWARE")
    try:
        assert_operator_package_safe(package)
    except Exception as exc:
        raise VirtualLiveGateDesignBuildError("P8A_OPERATOR_PACKAGE_UNSAFE") from exc
    effective_policy = policy or LiveGateDesignPolicy()

    risk_contract = _risk_contract(effective_policy)
    oms_contract = _oms_contract(effective_policy)
    live_contract = _live_contract(effective_policy)
    reconciliation_contract = _reconciliation_contract(effective_policy)
    approval_contract = _approval_contract(effective_policy)
    kill_switch_contract = _kill_switch_contract(effective_policy)
    audit_contract = _audit_contract(effective_policy)
    rollback_contract = _rollback_contract(effective_policy)
    contracts = (
        risk_contract,
        oms_contract,
        live_contract,
        reconciliation_contract,
        approval_contract,
        kill_switch_contract,
        audit_contract,
        rollback_contract,
    )

    package_ready = (
        package.status is OperatorPackageStatus.OPERATOR_PACKAGE_READY
        and package.active_head
        and package.review_id is not None
    )
    expected_fingerprint_matches = effective_policy.expected_package_fingerprint in (
        None,
        package.output_fingerprint,
    )
    if not expected_fingerprint_matches or any(
        item.status is DesignContractStatus.VIOLATION for item in contracts
    ):
        status = LiveGateDesignStatus.FAIL
    elif package_ready and all(
        item.status is DesignContractStatus.PASS for item in contracts
    ):
        status = LiveGateDesignStatus.DESIGN_READY
    else:
        status = LiveGateDesignStatus.NOT_READY

    reasons = ["P8A_DESIGN_ONLY_NO_SUBMIT"]
    if not package_ready:
        reasons.append("P8A_OPERATOR_PACKAGE_NOT_READY")
    if not expected_fingerprint_matches:
        reasons.append("P8A_PACKAGE_FINGERPRINT_EXPECTATION_MISMATCH")
    for name, contract in (
        ("RISK_POLICY", risk_contract),
        ("OMS_BOUNDARY", oms_contract),
        ("LIVE_GATE", live_contract),
        ("RECONCILIATION", reconciliation_contract),
        ("OPERATOR_APPROVAL", approval_contract),
        ("KILL_SWITCH", kill_switch_contract),
        ("AUDIT_LOG", audit_contract),
        ("ROLLBACK", rollback_contract),
    ):
        if contract.status is DesignContractStatus.MISSING:
            reasons.append(f"P8A_{name}_CONTRACT_MISSING")
        elif contract.status is DesignContractStatus.VIOLATION:
            reasons.append(f"P8A_{name}_CONTRACT_VIOLATION")
    if status is LiveGateDesignStatus.DESIGN_READY:
        reasons.append("P8A_ALL_DESIGN_CONTRACTS_PASS")

    payload = {
        "status": status.value,
        "operator_package_id": package.package_id,
        "readiness_id": package.readiness_id,
        "operator_package_status": package.status.value,
        "package_fingerprint": package.output_fingerprint,
        "design_policy_fingerprint": live_gate_design_policy_fingerprint(
            effective_policy
        ),
        "risk_policy_contract": risk_contract,
        "oms_boundary_contract": oms_contract,
        "live_gate_contract": live_contract,
        "reconciliation_contract": reconciliation_contract,
        "operator_approval_contract": approval_contract,
        "kill_switch_contract": kill_switch_contract,
        "audit_log_contract": audit_contract,
        "rollback_contract": rollback_contract,
        "no_submit_status": NoSubmitDesignStatus(),
        "reason_codes": sorted(set(reasons)),
        "next_implementation_steps": sorted(
            [
                "P8B_DURABLE_DESIGN_EVIDENCE_PERSISTENCE",
                "P8B_OPERATOR_AUTHORIZATION_STATE_MACHINE_DESIGN",
                "P8B_RISK_POLICY_VERSIONING_AND_APPROVAL",
                "P8B_FINAL_RECONCILIATION_GATE_DESIGN",
                "P8B_OMS_ADAPTER_NO_SUBMIT_CONTRACT",
            ]
        ),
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
    fingerprint = kis_virtual_live_gate_design_fingerprint(payload)
    return KisVirtualLiveGateDesignEvidence(
        design_id="VGD-" + fingerprint[:24],
        output_fingerprint=fingerprint,
        generated_at=now,
        **payload,
    )


def _risk_contract(policy: LiveGateDesignPolicy) -> RiskPolicyDesignContract:
    required = sorted(REQUIRED_RISK_CHECKS)
    defined = sorted(set(policy.defined_risk_checks))
    missing = sorted(set(required) - set(defined))
    return RiskPolicyDesignContract(
        required_checks=required,
        defined_checks=defined,
        missing_checks=missing,
        status=(
            DesignContractStatus.PASS
            if not missing
            else DesignContractStatus.MISSING
        ),
    )


def _oms_contract(policy: LiveGateDesignPolicy) -> OmsBoundaryDesignContract:
    states = sorted(set(policy.oms_states), key=lambda item: item.value)
    forbidden = sorted(
        set(states).intersection(_FORBIDDEN_OMS_STATES),
        key=lambda item: item.value,
    )
    missing = set(_REQUIRED_OMS_STATES) - set(states)
    required_flags = (
        policy.internal_order_id_only,
        policy.broker_order_id_pre_submission_forbidden,
        policy.oms_state_machine_defined,
        policy.idempotency_key_required,
        policy.protected_endpoint_calls_forbidden,
    )
    status = (
        DesignContractStatus.VIOLATION
        if forbidden or missing
        else DesignContractStatus.PASS
        if all(required_flags)
        else DesignContractStatus.MISSING
    )
    return OmsBoundaryDesignContract(
        internal_order_id_only=policy.internal_order_id_only,
        broker_order_id_pre_submission_forbidden=(
            policy.broker_order_id_pre_submission_forbidden
        ),
        oms_state_machine_defined=policy.oms_state_machine_defined,
        allowed_pre_submission_states=states,
        required_pre_submission_states=list(_REQUIRED_OMS_STATES),
        forbidden_runtime_states_present=forbidden,
        idempotency_key_required=policy.idempotency_key_required,
        protected_endpoint_calls_forbidden=policy.protected_endpoint_calls_forbidden,
        status=status,
    )


def _live_contract(policy: LiveGateDesignPolicy) -> LiveGateDesignContract:
    values = (
        policy.operator_approval_required,
        policy.dual_confirmation_required,
        policy.one_time_authorization_required,
        policy.authorization_expiry_required,
        policy.dry_run_replay_required,
        policy.final_pre_submit_reconciliation_required,
        policy.kill_switch_blocks_submission,
        policy.real_trading_environment_disabled,
        policy.live_auto_disabled,
    )
    return LiveGateDesignContract(
        operator_approval_required=policy.operator_approval_required,
        dual_confirmation_required=policy.dual_confirmation_required,
        one_time_authorization_required=policy.one_time_authorization_required,
        authorization_expiry_required=policy.authorization_expiry_required,
        dry_run_replay_required=policy.dry_run_replay_required,
        final_pre_submit_reconciliation_required=(
            policy.final_pre_submit_reconciliation_required
        ),
        kill_switch_blocks_submission=policy.kill_switch_blocks_submission,
        real_trading_environment_disabled=policy.real_trading_environment_disabled,
        live_auto_disabled=policy.live_auto_disabled,
        status=DesignContractStatus.PASS if all(values) else DesignContractStatus.MISSING,
    )


def _reconciliation_contract(
    policy: LiveGateDesignPolicy,
) -> ReconciliationDesignContract:
    complete = (
        policy.reconciliation_contract_defined
        and policy.final_pre_submit_reconciliation_required
    )
    return ReconciliationDesignContract(
        contract_defined=policy.reconciliation_contract_defined,
        final_pre_submit_required=policy.final_pre_submit_reconciliation_required,
        status=DesignContractStatus.PASS if complete else DesignContractStatus.MISSING,
    )


def _approval_contract(
    policy: LiveGateDesignPolicy,
) -> OperatorApprovalDesignContract:
    values = (
        policy.operator_approval_contract_defined,
        policy.operator_approval_required,
        policy.dual_confirmation_required,
        policy.one_time_authorization_required,
        policy.authorization_expiry_required,
    )
    return OperatorApprovalDesignContract(
        contract_defined=policy.operator_approval_contract_defined,
        operator_approval_required=policy.operator_approval_required,
        dual_confirmation_required=policy.dual_confirmation_required,
        one_time_authorization_required=policy.one_time_authorization_required,
        authorization_expiry_required=policy.authorization_expiry_required,
        status=DesignContractStatus.PASS if all(values) else DesignContractStatus.MISSING,
    )


def _kill_switch_contract(policy: LiveGateDesignPolicy) -> KillSwitchDesignContract:
    complete = (
        policy.kill_switch_contract_defined and policy.kill_switch_blocks_submission
    )
    return KillSwitchDesignContract(
        contract_defined=policy.kill_switch_contract_defined,
        active_switch_blocks_submission=policy.kill_switch_blocks_submission,
        status=DesignContractStatus.PASS if complete else DesignContractStatus.MISSING,
    )


def _audit_contract(policy: LiveGateDesignPolicy) -> AuditLogDesignContract:
    return AuditLogDesignContract(
        contract_defined=policy.audit_log_contract_defined,
        status=(
            DesignContractStatus.PASS
            if policy.audit_log_contract_defined
            else DesignContractStatus.MISSING
        ),
    )


def _rollback_contract(policy: LiveGateDesignPolicy) -> RollbackDesignContract:
    return RollbackDesignContract(
        contract_defined=policy.rollback_contract_defined,
        status=(
            DesignContractStatus.PASS
            if policy.rollback_contract_defined
            else DesignContractStatus.MISSING
        ),
    )
