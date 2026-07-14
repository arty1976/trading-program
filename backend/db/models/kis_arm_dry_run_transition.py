"""P9O append-only persistence rows for P9N ARM_DRY_RUN apply evidence."""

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


_FALSE_CHECKS = (
    CheckConstraint("rollout_started = false", name="adte_rollout_started_false"),
    CheckConstraint("shadow_activated = false", name="adte_shadow_activated_false"),
    CheckConstraint("activation_applied = false", name="adte_activation_applied_false"),
    CheckConstraint(
        "ranking_application_allowed = false",
        name="adte_ranking_application_false",
    ),
    CheckConstraint(
        "ranking_replacement_allowed = false", name="adte_ranking_replacement_false"
    ),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="adte_candidate_selection_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false",
        name="adte_adopted_ranking_authoritative_false",
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false",
        name="adte_target_weight_replacement_false",
    ),
    CheckConstraint("order_intent_allowed = false", name="adte_order_intent_false"),
    CheckConstraint(
        "target_order_path_allowed = false", name="adte_target_order_path_false"
    ),
    CheckConstraint("oms_submit_allowed = false", name="adte_oms_submit_allowed_false"),
    CheckConstraint("broker_order_allowed = false", name="adte_broker_order_false"),
    CheckConstraint("kis_path_allowed = false", name="adte_kis_path_false"),
    CheckConstraint("rollback_executed = false", name="adte_rollback_executed_false"),
    CheckConstraint(
        "rollback_execution_allowed = false", name="adte_rollback_execution_false"
    ),
    CheckConstraint(
        "virtual_execution_allowed = false", name="adte_virtual_execution_false"
    ),
    CheckConstraint(
        "order_submission_allowed = false", name="adte_order_submission_false"
    ),
    CheckConstraint("signing_allowed = false", name="adte_signing_allowed_false"),
    CheckConstraint("cash_order_allowed = false", name="adte_cash_order_allowed_false"),
    CheckConstraint("submitted = false", name="adte_submitted_false"),
    CheckConstraint(
        "order_endpoint_called = false", name="adte_order_endpoint_false"
    ),
    CheckConstraint(
        "signing_endpoint_called = false", name="adte_signing_endpoint_false"
    ),
    CheckConstraint(
        "cash_order_endpoint_called = false", name="adte_cash_order_endpoint_false"
    ),
    CheckConstraint(
        "oms_submit_attempted = false", name="adte_oms_submit_attempted_false"
    ),
    CheckConstraint("live_auto_enabled = false", name="adte_live_auto_enabled_false"),
    CheckConstraint(
        "kis_real_order_enabled = false", name="adte_kis_real_order_enabled_false"
    ),
    CheckConstraint("paper_order_allowed = false", name="adte_paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="adte_oms_draft_false"),
)


class KisArmDryRunTransitionApplyRecord(Base):
    __tablename__ = "kis_arm_dry_run_transition_applies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ARM_DRY_RUN_APPLIED', 'ARM_DRY_RUN_APPLY_BLOCKED')",
            name="adte_status_valid",
        ),
        CheckConstraint("apply_id LIKE 'ADTE-%'", name="adte_apply_id_prefix"),
        CheckConstraint(
            "authorization_id LIKE 'NSAE-%'", name="adte_authorization_id_prefix"
        ),
        CheckConstraint("readiness_id LIKE 'NRRE-%'", name="adte_readiness_id_prefix"),
        CheckConstraint("reset_apply_id LIKE 'RSTE-%'", name="adte_reset_apply_prefix"),
        CheckConstraint(
            "source_reset_transition_id LIKE 'CRAT-%'",
            name="adte_source_reset_transition_prefix",
        ),
        CheckConstraint(
            "source_confirm_transition_id LIKE 'CRAT-%'",
            name="adte_source_confirm_transition_prefix",
        ),
        CheckConstraint(
            "(status = 'ARM_DRY_RUN_APPLIED' "
            "AND transition_applied = true "
            "AND arm_dry_run_applied = true "
            "AND dry_run_armed = true "
            "AND applied_transition_id IS NOT NULL "
            "AND observed_pre_apply_state = 'DISABLED' "
            "AND observed_pre_apply_output_mode = 'NONE' "
            "AND resulting_activation_state = 'DRY_RUN_ARMED' "
            "AND resulting_output_mode = 'DRY_RUN') OR "
            "(status = 'ARM_DRY_RUN_APPLY_BLOCKED' "
            "AND transition_applied = false "
            "AND arm_dry_run_applied = false "
            "AND dry_run_armed = false "
            "AND applied_transition_id IS NULL "
            "AND resulting_activation_state IS NULL "
            "AND resulting_output_mode IS NULL)",
            name="adte_status_consistent",
        ),
        CheckConstraint("network_calls = 0", name="adte_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    readiness_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    readiness_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    reset_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_close_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_reset_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_confirm_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_pre_apply_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applier_operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    approver_ids: Mapped[list] = mapped_column(JSON, nullable=False)
    observed_pre_apply_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_pre_apply_output_mode: Mapped[str] = mapped_column(
        String(30), nullable=False
    )
    resulting_activation_state: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    resulting_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_journal_replay_verified: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    readiness_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lineage_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_state_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    head_is_reset: Mapped[bool] = mapped_column(Boolean, nullable=False)
    previous_is_confirm_rollback: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_gate_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    applier_is_approver: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    arm_dry_run_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dry_run_armed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    source_gate_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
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
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisArmDryRunTransitionLineageRecord(Base):
    __tablename__ = "kis_arm_dry_run_transition_lineage"
    __table_args__ = (
        UniqueConstraint("apply_id", "sequence_index", name="adte_lineage_seq_unique"),
        UniqueConstraint("apply_id", "transition_id", name="adte_lineage_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"),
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


class KisArmDryRunAuthorizationLineageRecord(Base):
    __tablename__ = "kis_arm_dry_run_authorization_lineage"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="adte_authorization_action_valid",
        ),
        UniqueConstraint("apply_id", "sequence_index", name="adte_auth_seq_unique"),
        UniqueConstraint("apply_id", "action_id", name="adte_auth_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"),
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
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisArmDryRunTransitionReviewRecord(Base):
    __tablename__ = "kis_arm_dry_run_transition_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="adte_review_decision_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
