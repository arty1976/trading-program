"""P9J append-only persistence rows for P9I RESET transition-apply evidence."""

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
    CheckConstraint(
        "rollback_executed = false", name="reset_apply_rollback_executed_false"
    ),
    CheckConstraint(
        "rollback_execution_allowed = false",
        name="reset_apply_rollback_execution_false",
    ),
    CheckConstraint(
        "ranking_application_allowed = false",
        name="reset_apply_ranking_application_false",
    ),
    CheckConstraint(
        "ranking_replacement_allowed = false",
        name="reset_apply_ranking_replacement_false",
    ),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="reset_apply_candidate_selection_replacement_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false",
        name="reset_apply_adopted_ranking_authoritative_false",
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false",
        name="reset_apply_target_weight_replacement_false",
    ),
    CheckConstraint(
        "virtual_execution_allowed = false", name="reset_apply_virtual_execution_false"
    ),
    CheckConstraint(
        "order_submission_allowed = false", name="reset_apply_order_submission_false"
    ),
    CheckConstraint("hashkey_allowed = false", name="reset_apply_hashkey_allowed_false"),
    CheckConstraint("signing_allowed = false", name="reset_apply_signing_allowed_false"),
    CheckConstraint(
        "cash_order_allowed = false", name="reset_apply_cash_order_allowed_false"
    ),
    CheckConstraint(
        "oms_submit_allowed = false", name="reset_apply_oms_submit_allowed_false"
    ),
    CheckConstraint("submitted = false", name="reset_apply_submitted_false"),
    CheckConstraint(
        "order_endpoint_called = false", name="reset_apply_order_endpoint_false"
    ),
    CheckConstraint(
        "signing_endpoint_called = false", name="reset_apply_signing_endpoint_false"
    ),
    CheckConstraint(
        "cash_order_endpoint_called = false",
        name="reset_apply_cash_order_endpoint_false",
    ),
    CheckConstraint(
        "oms_submit_attempted = false", name="reset_apply_oms_submit_false"
    ),
    CheckConstraint("live_auto_enabled = false", name="reset_apply_live_auto_false"),
    CheckConstraint(
        "kis_real_order_enabled = false", name="reset_apply_kis_real_order_false"
    ),
    CheckConstraint("kis_path_allowed = false", name="reset_apply_kis_path_false"),
    CheckConstraint(
        "order_intent_allowed = false", name="reset_apply_order_intent_false"
    ),
    CheckConstraint("paper_order_allowed = false", name="reset_apply_paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="reset_apply_oms_draft_false"),
)


class KisResetTransitionApplyRecord(Base):
    __tablename__ = "kis_reset_transition_applies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RESET_APPLIED', 'RESET_APPLY_BLOCKED')",
            name="reset_apply_status_valid",
        ),
        CheckConstraint(
            "(transition_applied = true AND reset_applied = true "
            "AND status = 'RESET_APPLIED') OR "
            "(transition_applied = false AND reset_applied = false "
            "AND status = 'RESET_APPLY_BLOCKED')",
            name="reset_apply_status_consistent",
        ),
        CheckConstraint(
            "(transition_applied = true AND applied_transition_id IS NOT NULL "
            "AND resulting_activation_state = 'DISABLED' "
            "AND resulting_output_mode = 'NONE') OR "
            "(transition_applied = false AND applied_transition_id IS NULL "
            "AND resulting_activation_state IS NULL AND resulting_output_mode IS NULL)",
            name="reset_apply_resulting_state_valid",
        ),
        CheckConstraint("network_calls = 0", name="reset_apply_network_calls_zero"),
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
    close_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    close_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_activation_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    current_activation_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    applier_operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    approver_names: Mapped[list] = mapped_column(JSON, nullable=False)
    authorization_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    resulting_activation_state: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resulting_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
    close_still_closed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_state_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    head_is_confirm_rollback: Mapped[bool] = mapped_column(Boolean, nullable=False)
    applier_is_approver: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reset_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    virtual_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_submission_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    hashkey_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    submitted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    signing_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    cash_order_endpoint_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_submit_attempted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_auto_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_real_order_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    kis_path_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisResetTransitionLineageRecord(Base):
    __tablename__ = "kis_reset_transition_lineage"
    __table_args__ = (
        UniqueConstraint("apply_id", "sequence_index", name="reset_lineage_seq_unique"),
        UniqueConstraint("apply_id", "transition_id", name="reset_lineage_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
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
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    transition_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    transition_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisResetAuthorizationLineageRecord(Base):
    __tablename__ = "kis_reset_authorization_lineage"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="reset_authorization_action_valid",
        ),
        UniqueConstraint(
            "apply_id", "sequence_index", name="reset_authorization_seq_unique"
        ),
        UniqueConstraint("apply_id", "action_id", name="reset_authorization_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    close_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    close_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisResetTransitionReviewRecord(Base):
    __tablename__ = "kis_reset_transition_reviews"
    __table_args__ = (
        CheckConstraint("decision IN ('ACK', 'DISPUTE')", name="reset_review_decision_valid"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
