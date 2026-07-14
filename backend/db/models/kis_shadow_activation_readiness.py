"""P9Q append-only rows for DRY_RUN_ARMED shadow-activation readiness.

The readiness row snapshots P9O/P9P/P8U/P8T verification facts and proposes a
future ``ACTIVATE_SHADOW`` transition. It is evidence only: every execution,
ranking replacement, order, OMS, KIS, broker, signing, and network flag is pinned
false with ``network_calls = 0``.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import Base


_FALSE_FLAG_COLUMNS = (
    "transition_applied",
    "arm_dry_run_applied",
    "activate_shadow_applied",
    "shadow_activated",
    "shadow_activation_authorized",
    "rollout_started",
    "dual_write_started",
    "activation_applied",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
    "rollback_executed",
    "rollback_execution_allowed",
    "virtual_execution_allowed",
    "order_submission_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "paper_order_allowed",
    "oms_draft_allowed",
)

_FALSE_CHECKS = tuple(
    CheckConstraint(f"{name} = false", name=f"sare_{name}_false")
    for name in _FALSE_FLAG_COLUMNS
)


class KisShadowActivationReadinessRecord(Base):
    __tablename__ = "kis_shadow_activation_readiness"
    __table_args__ = (
        CheckConstraint("readiness_id LIKE 'SARE-%'", name="sare_id_prefix"),
        CheckConstraint("arm_dry_run_apply_id LIKE 'ADTE-%'", name="sare_adte_prefix"),
        CheckConstraint(
            "new_rollout_start_authorization_id LIKE 'NSAE-%'",
            name="sare_nsae_prefix",
        ),
        CheckConstraint(
            "new_rollout_readiness_id LIKE 'NRRE-%'", name="sare_nrre_prefix"
        ),
        CheckConstraint("reset_apply_id LIKE 'RSTE-%'", name="sare_rste_prefix"),
        CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'", name="sare_rsae_prefix"
        ),
        CheckConstraint("rollback_close_id LIKE 'CTAE-%'", name="sare_ctae_prefix"),
        CheckConstraint(
            "confirm_transition_id LIKE 'CRAT-%'", name="sare_confirm_crat_prefix"
        ),
        CheckConstraint(
            "reset_transition_id LIKE 'CRAT-%'", name="sare_reset_crat_prefix"
        ),
        CheckConstraint(
            "arm_dry_run_transition_id IS NULL OR arm_dry_run_transition_id LIKE 'CRAT-%'",
            name="sare_arm_crat_prefix",
        ),
        CheckConstraint("adoption_id LIKE 'FSA-%'", name="sare_fsa_prefix"),
        CheckConstraint(
            "source_gate_id IS NULL OR source_gate_id LIKE 'CRRG-%'",
            name="sare_crrg_prefix",
        ),
        CheckConstraint(
            "readiness_status IN ('SHADOW_ACTIVATION_READY_CANDIDATE', "
            "'SHADOW_ACTIVATION_READINESS_BLOCKED', "
            "'SHADOW_ACTIVATION_READINESS_DISPUTED')",
            name="sare_status_valid",
        ),
        CheckConstraint(
            "proposed_action = 'ACTIVATE_SHADOW' "
            "AND proposed_from_state = 'DRY_RUN_ARMED' "
            "AND proposed_to_state = 'SHADOW_ACTIVE' "
            "AND proposed_output_mode = 'DUAL_WRITE_SHADOW'",
            name="sare_proposed_transition_canonical",
        ),
        CheckConstraint(
            "dual_operator_required = true AND required_transition_operators = 2",
            name="sare_dual_operator_required",
        ),
        CheckConstraint(
            "readiness_status <> 'SHADOW_ACTIVATION_READY_CANDIDATE' OR "
            "(shadow_activation_ready_candidate = true "
            "AND observed_activation_state = 'DRY_RUN_ARMED' "
            "AND observed_output_mode = 'DRY_RUN' "
            "AND observed_activation_head = arm_dry_run_transition_id "
            "AND arm_dry_run_transition_id IS NOT NULL "
            "AND arm_dry_run_close_status = 'ARM_DRY_RUN_TRANSITION_CLOSED' "
            "AND arm_dry_run_transition_closed = true "
            "AND arm_dry_run_replay_verified = true "
            "AND authorization_audit_verified = true "
            "AND authorization_valid_at_apply = true "
            "AND authorization_revoked_before_apply = false "
            "AND authorization_revoked_after_apply = false "
            "AND historical_readiness_verified = true "
            "AND activation_binding_verified = true "
            "AND source_gate_verified = true "
            "AND lineage_verified = true)",
            name="sare_ready_candidate_consistent",
        ),
        CheckConstraint(
            "readiness_status = 'SHADOW_ACTIVATION_READY_CANDIDATE' OR "
            "shadow_activation_ready_candidate = false",
            name="sare_non_ready_not_candidate",
        ),
        CheckConstraint("network_calls = 0", name="sare_network_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    readiness_status: Mapped[str] = mapped_column(String(60), nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    arm_dry_run_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    arm_dry_run_apply_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    arm_dry_run_close_status: Mapped[str] = mapped_column(String(60), nullable=False)
    new_rollout_start_authorization_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    new_rollout_readiness_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    new_rollout_readiness_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    reset_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_close_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    confirm_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reset_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    arm_dry_run_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_activation_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    dual_operator_required: Mapped[bool] = mapped_column(Boolean, nullable=False)
    required_transition_operators: Mapped[int] = mapped_column(Integer, nullable=False)
    arm_dry_run_transition_closed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    arm_dry_run_replay_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_audit_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_valid_at_apply: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_currently_expired: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_expired_after_apply: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_revoked_before_apply: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_revoked_after_apply: Mapped[bool] = mapped_column(Boolean, nullable=False)
    historical_readiness_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_gate_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lineage_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activation_ready_candidate: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    arm_dry_run_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activate_shadow_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activated: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activation_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dual_write_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activation_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_order_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    broker_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    virtual_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_submission_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationReadinessLineageRecord(Base):
    __tablename__ = "kis_shadow_activation_readiness_lineage"
    __table_args__ = (
        CheckConstraint(
            "lineage_type IN ('P9O_ARM_DRY_RUN_CLOSE', 'P9N_ARM_DRY_RUN_APPLY', "
            "'P9P_START_AUTHORIZATION_AUDIT', 'P9M_START_AUTHORIZATION', "
            "'P9L_NEW_ROLLOUT_READINESS', 'P9J_RESET_CLOSE', 'P9I_RESET_APPLY', "
            "'P9K_RESET_AUTHORIZATION', 'P9E_ROLLBACK_CLOSE', "
            "'P9C_CONFIRM_AUTHORIZATION', 'P9B_CONFIRM_CANDIDATE', "
            "'P9A_ROLLBACK_APPLY', 'P8Z_REQUEST_AUTHORIZATION', "
            "'P8Y_MONITORING_CANDIDATE', 'P8X_MONITORING_SUMMARY', "
            "'P8U_CONFIRM_TRANSITION', 'P8U_RESET_TRANSITION', "
            "'P8U_ARM_DRY_RUN_TRANSITION', 'P8T_PROMOTION_GATE', "
            "'P8S_ADOPTION', 'P8R_SOURCE_GATE')",
            name="sare_lineage_type_valid",
        ),
        UniqueConstraint("readiness_id", "sequence_index", name="sare_lineage_seq_unique"),
        UniqueConstraint("readiness_id", "lineage_type", name="sare_lineage_type_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey("kis_shadow_activation_readiness.readiness_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_type: Mapped[str] = mapped_column(String(50), nullable=False)
    lineage_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_lineage_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowActivationReadinessReviewRecord(Base):
    __tablename__ = "kis_shadow_activation_readiness_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="sare_review_decision_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey("kis_shadow_activation_readiness.readiness_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
