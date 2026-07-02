"""P8A risk, OMS, reconciliation, and live-gate design evidence models."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.paper_trading.ledger_models import paper_fingerprint
from backend.portfolio.kis_virtual_operator_package_models import (
    OperatorPackageStatus,
)


KIS_VIRTUAL_LIVE_GATE_DESIGN_SCHEMA_VERSION = "p8a.v1"

REQUIRED_RISK_CHECKS = (
    "max_order_notional",
    "max_batch_notional",
    "max_daily_notional",
    "max_symbol_exposure",
    "max_sector_exposure",
    "max_loss_limit",
    "max_open_orders",
    "cash_available_check",
    "holdings_available_check",
    "duplicate_order_check",
    "pending_order_conflict_check",
    "trading_halt_check",
    "market_session_check",
    "price_band_check",
    "stale_quote_check",
)


class LiveGateDesignStatus(StrEnum):
    DESIGN_READY = "DESIGN_READY"
    NOT_READY = "NOT_READY"
    FAIL = "FAIL"


class DesignContractStatus(StrEnum):
    PASS = "PASS"
    MISSING = "MISSING"
    VIOLATION = "VIOLATION"


class OmsDesignState(StrEnum):
    CREATED = "CREATED"
    RISK_CHECKED = "RISK_CHECKED"
    APPROVED_FOR_SUBMISSION = "APPROVED_FOR_SUBMISSION"
    SUBMITTED = "SUBMITTED"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    FILLED = "FILLED"


class LiveGateDesignPolicy(BaseModel):
    """Design completeness input; it never configures a runtime order path."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    defined_risk_checks: list[str] = Field(
        default_factory=lambda: list(REQUIRED_RISK_CHECKS)
    )
    oms_states: list[OmsDesignState] = Field(
        default_factory=lambda: [
            OmsDesignState.CREATED,
            OmsDesignState.RISK_CHECKED,
            OmsDesignState.APPROVED_FOR_SUBMISSION,
        ]
    )
    internal_order_id_only: bool = True
    broker_order_id_pre_submission_forbidden: bool = True
    oms_state_machine_defined: bool = True
    idempotency_key_required: bool = True
    protected_endpoint_calls_forbidden: bool = True
    operator_approval_required: bool = True
    dual_confirmation_required: bool = True
    one_time_authorization_required: bool = True
    authorization_expiry_required: bool = True
    dry_run_replay_required: bool = True
    final_pre_submit_reconciliation_required: bool = True
    kill_switch_blocks_submission: bool = True
    real_trading_environment_disabled: bool = True
    live_auto_disabled: bool = True
    reconciliation_contract_defined: bool = True
    operator_approval_contract_defined: bool = True
    kill_switch_contract_defined: bool = True
    audit_log_contract_defined: bool = True
    rollback_contract_defined: bool = True
    expected_package_fingerprint: str | None = Field(
        default=None, pattern=r"^[0-9a-f]{64}$"
    )

    @field_validator("defined_risk_checks")
    @classmethod
    def normalize_risk_checks(cls, value: list[str]) -> list[str]:
        return sorted({item.strip().lower() for item in value if item.strip()})

    @field_validator("oms_states")
    @classmethod
    def normalize_oms_states(cls, value: list[OmsDesignState]) -> list[OmsDesignState]:
        return sorted(set(value), key=lambda item: item.value)


class RiskPolicyDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    required_checks: list[str]
    defined_checks: list[str]
    missing_checks: list[str]
    status: DesignContractStatus


class OmsBoundaryDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    internal_order_id_only: bool
    broker_order_id_pre_submission_forbidden: bool
    oms_state_machine_defined: bool
    allowed_pre_submission_states: list[OmsDesignState]
    required_pre_submission_states: list[OmsDesignState]
    forbidden_runtime_states_present: list[OmsDesignState]
    idempotency_key_required: bool
    protected_endpoint_calls_forbidden: bool
    status: DesignContractStatus


class LiveGateDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    operator_approval_required: bool
    dual_confirmation_required: bool
    one_time_authorization_required: bool
    authorization_expiry_required: bool
    dry_run_replay_required: bool
    final_pre_submit_reconciliation_required: bool
    kill_switch_blocks_submission: bool
    real_trading_environment_disabled: bool
    live_auto_disabled: bool
    status: DesignContractStatus


class ReconciliationDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_defined: bool
    authoritative_state_required: Literal[True] = True
    final_pre_submit_required: bool
    mismatch_blocks_submission: Literal[True] = True
    freshness_check_required: Literal[True] = True
    status: DesignContractStatus


class OperatorApprovalDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_defined: bool
    operator_approval_required: bool
    dual_confirmation_required: bool
    one_time_authorization_required: bool
    authorization_expiry_required: bool
    status: DesignContractStatus


class KillSwitchDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_defined: bool
    active_switch_blocks_submission: bool
    durable_state_required: Literal[True] = True
    reset_requires_operator_review: Literal[True] = True
    status: DesignContractStatus


class AuditLogDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_defined: bool
    append_only_required: Literal[True] = True
    lineage_fingerprints_required: Literal[True] = True
    sensitive_data_redaction_required: Literal[True] = True
    gate_decision_required: Literal[True] = True
    status: DesignContractStatus


class RollbackDesignContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    contract_defined: bool
    automatic_resubmit_forbidden: Literal[True] = True
    reconciliation_before_retry: Literal[True] = True
    compensating_evidence_required: Literal[True] = True
    operator_escalation_required: Literal[True] = True
    status: DesignContractStatus


class NoSubmitDesignStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    design_only: Literal[True] = True
    grants_order_permission: Literal[False] = False
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False


class KisVirtualLiveGateDesignEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    design_id: str = Field(pattern=r"^VGD-[0-9a-f]{24}$")
    schema_version: str = KIS_VIRTUAL_LIVE_GATE_DESIGN_SCHEMA_VERSION
    status: LiveGateDesignStatus
    operator_package_id: str = Field(pattern=r"^VOP-[0-9a-f]{24}$")
    readiness_id: str = Field(pattern=r"^MVR-[0-9a-f]{24}$")
    operator_package_status: OperatorPackageStatus
    package_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    design_policy_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    risk_policy_contract: RiskPolicyDesignContract
    oms_boundary_contract: OmsBoundaryDesignContract
    live_gate_contract: LiveGateDesignContract
    reconciliation_contract: ReconciliationDesignContract
    operator_approval_contract: OperatorApprovalDesignContract
    kill_switch_contract: KillSwitchDesignContract
    audit_log_contract: AuditLogDesignContract
    rollback_contract: RollbackDesignContract
    no_submit_status: NoSubmitDesignStatus
    reason_codes: list[str] = Field(min_length=1)
    next_implementation_steps: list[str] = Field(min_length=1)
    network_calls: Literal[0] = 0
    virtual_execution_allowed: Literal[False] = False
    order_submission_allowed: Literal[False] = False
    hashkey_allowed: Literal[False] = False
    signing_allowed: Literal[False] = False
    cash_order_allowed: Literal[False] = False
    oms_submit_allowed: Literal[False] = False
    submitted: Literal[False] = False
    order_endpoint_called: Literal[False] = False
    signing_endpoint_called: Literal[False] = False
    cash_order_endpoint_called: Literal[False] = False
    oms_submit_attempted: Literal[False] = False
    live_auto_enabled: Literal[False] = False
    kis_real_order_enabled: Literal[False] = False
    generated_at: datetime
    output_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason_codes", "next_implementation_steps")
    @classmethod
    def normalize_codes(cls, value: list[str]) -> list[str]:
        normalized = sorted({item.strip().upper() for item in value if item.strip()})
        if not normalized:
            raise ValueError("design codes must not be empty")
        return normalized

    @field_validator("generated_at")
    @classmethod
    def require_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("generated_at must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_design(self) -> "KisVirtualLiveGateDesignEvidence":
        contracts = (
            self.risk_policy_contract,
            self.oms_boundary_contract,
            self.live_gate_contract,
            self.reconciliation_contract,
            self.operator_approval_contract,
            self.kill_switch_contract,
            self.audit_log_contract,
            self.rollback_contract,
        )
        if self.status is LiveGateDesignStatus.DESIGN_READY:
            if self.operator_package_status is not OperatorPackageStatus.OPERATOR_PACKAGE_READY:
                raise ValueError("DESIGN_READY requires OPERATOR_PACKAGE_READY")
            if any(item.status is not DesignContractStatus.PASS for item in contracts):
                raise ValueError("DESIGN_READY requires every design contract to pass")
        if (
            self.status is LiveGateDesignStatus.FAIL
            and not any(item.status is DesignContractStatus.VIOLATION for item in contracts)
            and "P8A_PACKAGE_FINGERPRINT_EXPECTATION_MISMATCH"
            not in self.reason_codes
        ):
            raise ValueError("FAIL requires a design contract violation")
        fingerprint = kis_virtual_live_gate_design_fingerprint(self)
        if fingerprint != self.output_fingerprint:
            raise ValueError("live-gate design fingerprint mismatch")
        if self.design_id != "VGD-" + fingerprint[:24]:
            raise ValueError("live-gate design ID mismatch")
        return self


def live_gate_design_policy_fingerprint(policy: LiveGateDesignPolicy) -> str:
    return paper_fingerprint(policy.model_dump(mode="json"))


def kis_virtual_live_gate_design_fingerprint(
    value: KisVirtualLiveGateDesignEvidence | dict[str, Any],
) -> str:
    payload = _payload(value)
    payload.setdefault("schema_version", KIS_VIRTUAL_LIVE_GATE_DESIGN_SCHEMA_VERSION)
    for key in ("design_id", "generated_at", "output_fingerprint"):
        payload.pop(key, None)
    return paper_fingerprint(payload)


def _payload(value: BaseModel | dict[str, Any]) -> dict[str, Any]:
    source = value.model_dump(mode="python") if isinstance(value, BaseModel) else dict(value)
    return _jsonable(source)


def _jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _jsonable(value.model_dump(mode="python"))
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, StrEnum):
        return value.value
    return value
