"""P9E append-only persistence rows for P9D confirm transition-apply evidence.

Four tables: the P9D ``CTAE`` apply evidence (carrying the whole rollback chain's
ids), the P8U ``CRAT`` transition lineage that produced the ROLLED_BACK head, the
P9C ``CFAA`` authorization action lineage that permitted it, and post-close
operator ACK / DISPUTE reviews.

``transition_applied`` is a real stored boolean on the apply table -- P9D may set
it true, meaning the P8U journal advanced to ROLLED_BACK. Everything that would
constitute an *executed* rollback stays pinned false at the constraint level:
``rollback_executed``, ``rollback_execution_allowed``, every ranking-replacement
permission, and every order / OMS / KIS flag, with ``network_calls`` == 0.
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


# P9D apply evidence carries 24 no-execution flags; all pinned false.
# ``transition_applied`` is deliberately absent: P9D may set it true.
_FALSE_CHECKS = (
    CheckConstraint("rollback_executed = false", name="rollback_executed_false"),
    CheckConstraint("rollback_execution_allowed = false", name="rollback_execution_false"),
    CheckConstraint("ranking_application_allowed = false", name="ranking_application_false"),
    CheckConstraint("ranking_replacement_allowed = false", name="ranking_replacement_false"),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="candidate_selection_replacement_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false", name="adopted_ranking_authoritative_false"
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false", name="target_weight_replacement_false"
    ),
    CheckConstraint("virtual_execution_allowed = false", name="virtual_execution_false"),
    CheckConstraint("order_submission_allowed = false", name="order_submission_false"),
    CheckConstraint("hashkey_allowed = false", name="hashkey_allowed_false"),
    CheckConstraint("signing_allowed = false", name="signing_allowed_false"),
    CheckConstraint("cash_order_allowed = false", name="cash_order_allowed_false"),
    CheckConstraint("oms_submit_allowed = false", name="oms_submit_allowed_false"),
    CheckConstraint("submitted = false", name="submitted_false"),
    CheckConstraint("order_endpoint_called = false", name="order_endpoint_false"),
    CheckConstraint("signing_endpoint_called = false", name="signing_endpoint_false"),
    CheckConstraint("cash_order_endpoint_called = false", name="cash_order_endpoint_false"),
    CheckConstraint("oms_submit_attempted = false", name="oms_submit_false"),
    CheckConstraint("live_auto_enabled = false", name="live_auto_false"),
    CheckConstraint("kis_real_order_enabled = false", name="kis_real_order_false"),
    CheckConstraint("kis_path_allowed = false", name="kis_path_allowed_false"),
    CheckConstraint("order_intent_allowed = false", name="order_intent_false"),
    CheckConstraint("paper_order_allowed = false", name="paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="oms_draft_false"),
)


class KisConfirmTransitionApplyRecord(Base):
    __tablename__ = "kis_confirm_transition_applies"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ROLLED_BACK_APPLIED', 'CONFIRM_APPLY_BLOCKED')",
            name="confirm_apply_status_valid",
        ),
        # transition_applied is true exactly when the status says so.
        CheckConstraint(
            "(transition_applied = true AND status = 'ROLLED_BACK_APPLIED') "
            "OR (transition_applied = false AND status = 'CONFIRM_APPLY_BLOCKED')",
            name="confirm_apply_status_consistent",
        ),
        # A closed chain must record the terminal state; a blocked one must not.
        CheckConstraint(
            "(transition_applied = true AND resulting_activation_state = 'ROLLED_BACK' "
            "AND resulting_output_mode = 'NONE') "
            "OR (transition_applied = false AND resulting_activation_state IS NULL "
            "AND resulting_output_mode IS NULL)",
            name="confirm_apply_resulting_state_valid",
        ),
        CheckConstraint("network_calls = 0", name="confirm_apply_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    # -- rollback chain carry-through -------------------------------------
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # ---------------------------------------------------------------------
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    applier_operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    resulting_activation_state: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resulting_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
    confirm_candidate_still_valid: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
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


class KisConfirmTransitionLineageRecord(Base):
    """One P8U CRAT transition of the chain the confirm apply observed / extended."""

    __tablename__ = "kis_confirm_transition_lineage"
    __table_args__ = (
        UniqueConstraint("apply_id", "sequence_index", name="confirm_lineage_seq_unique"),
        UniqueConstraint("apply_id", "transition_id", name="confirm_lineage_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_confirm_transition_applies.apply_id", ondelete="RESTRICT"),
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


class KisConfirmAuthorizationLineageRecord(Base):
    """One P9C CFAA authorization action that led to the CONFIRM_ROLLBACK permission."""

    __tablename__ = "kis_confirm_authorization_lineage"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="confirm_authorization_action_valid",
        ),
        UniqueConstraint(
            "apply_id", "sequence_index", name="confirm_authorization_seq_unique"
        ),
        UniqueConstraint("apply_id", "action_id", name="confirm_authorization_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_confirm_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    action_id: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    action_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisConfirmTransitionReviewRecord(Base):
    __tablename__ = "kis_confirm_transition_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="confirm_review_decision_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_confirm_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
