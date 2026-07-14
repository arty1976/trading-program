"""P9P append-only persistence rows for P9M new-rollout start authorization."""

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
    "rollout_started",
    "transition_applied",
    "arm_dry_run_applied",
    "dry_run_armed",
    "shadow_activated",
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
    "reset_applied",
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
    CheckConstraint(f"{name} = false", name=f"nsae_{name}_false")
    for name in _FALSE_FLAG_COLUMNS
)


class KisNewRolloutStartAuthorizationRecord(Base):
    __tablename__ = "kis_new_rollout_start_authorization"
    __table_args__ = (
        CheckConstraint("authorization_id LIKE 'NSAE-%'", name="nsae_id_prefix"),
        CheckConstraint("readiness_id LIKE 'NRRE-%'", name="nsae_readiness_id_prefix"),
        CheckConstraint("reset_apply_id LIKE 'RSTE-%'", name="nsae_reset_apply_prefix"),
        CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'",
            name="nsae_reset_authorization_prefix",
        ),
        CheckConstraint(
            "status IN ('NEW_ROLLOUT_START_AUTHORIZED', "
            "'AUTHORIZATION_PENDING', 'AUTHORIZATION_PARTIALLY_APPROVED', "
            "'AUTHORIZATION_REJECTED', 'AUTHORIZATION_WITHDRAWN', "
            "'AUTHORIZATION_EXPIRED', 'AUTHORIZATION_BLOCKED')",
            name="nsae_status_valid",
        ),
        CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name="nsae_lifecycle_valid",
        ),
        CheckConstraint(
            "status <> 'NEW_ROLLOUT_START_AUTHORIZED' OR "
            "(readiness_verified = true AND activation_binding_verified = true "
            "AND lineage_verified = true AND start_authorized = true "
            "AND lifecycle = 'AUTHORIZED' AND approval_count >= required_approvals "
            "AND reset_transition_id IS NOT NULL "
            "AND observed_activation_state = 'DISABLED' "
            "AND observed_output_mode = 'NONE' "
            "AND proposed_action = 'ARM_DRY_RUN' "
            "AND proposed_from_state = 'DISABLED' "
            "AND proposed_to_state = 'DRY_RUN_ARMED')",
            name="nsae_authorized_consistent",
        ),
        CheckConstraint("network_calls = 0", name="nsae_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False)
    lifecycle: Mapped[str] = mapped_column(String(30), nullable=False)
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reset_close_id: Mapped[str] = mapped_column(String(64), nullable=False)
    reset_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_authorization_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    rollback_close_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    approval_count: Mapped[int] = mapped_column(Integer, nullable=False)
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False)
    approver_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    first_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    rejected_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    readiness_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lineage_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    start_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    snapshot_prefix_length: Mapped[int] = mapped_column(Integer, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    arm_dry_run_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dry_run_armed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activated: Mapped[bool] = mapped_column(Boolean, nullable=False)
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
    reset_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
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


class KisNewRolloutStartAuthorizationActionRecord(Base):
    __tablename__ = "kis_new_rollout_start_authorization_actions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="nsaa_action_valid",
        ),
        CheckConstraint("action_id LIKE 'NSAA-%'", name="nsaa_id_prefix"),
        UniqueConstraint("authorization_id", "sequence_index", name="nsaa_seq_unique"),
        UniqueConstraint("authorization_id", "action_id", name="nsaa_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_new_rollout_start_authorization.authorization_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    post_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisNewRolloutStartAuthorizationActivationLineageRecord(Base):
    __tablename__ = "kis_new_rollout_start_authorization_activation_lineage"
    __table_args__ = (
        UniqueConstraint(
            "authorization_id", "sequence_index", name="nsae_activation_seq_unique"
        ),
        UniqueConstraint(
            "authorization_id", "transition_id", name="nsae_activation_id_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_new_rollout_start_authorization.authorization_id",
            ondelete="RESTRICT",
        ),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transition_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    transition_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
