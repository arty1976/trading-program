"""P9B append-only persistence rows for P9A rollback transition-apply evidence.

Five tables: the P9A ``RTAE`` apply evidence, the P8U ``CRAT`` transition lineage
that produced it, the P9B-native ``RTPE`` preflight records, operator CONFIRM /
DISPUTE / ACK reviews, and the ``CONFIRM_ROLLBACK`` review candidates a CONFIRM
raises.

``transition_applied`` is a real stored boolean on the apply table -- P9A may set
it true, meaning the P8U journal advanced. Everything that would constitute an
*executed* rollback stays pinned false at the constraint level: ``rollback_executed``,
``rollback_execution_allowed``, every ranking-replacement permission, and every
order / OMS / KIS flag, with ``network_calls`` == 0.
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


# P9A apply evidence carries 24 no-execution flags; all pinned false.
# ``transition_applied`` is deliberately absent: P9A may set it true.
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


class KisRollbackTransitionApplyRecord(Base):
    __tablename__ = "kis_rollback_transition_applies"
    __table_args__ = (
        CheckConstraint(
            "apply_mode IN ('PREFLIGHT', 'APPLY')", name="rollback_apply_mode_valid"
        ),
        CheckConstraint(
            "status IN ('ROLLBACK_REQUESTED_APPLIED', 'APPLY_BLOCKED')",
            name="rollback_apply_status_valid",
        ),
        # A PREFLIGHT record can never claim the journal advanced.
        CheckConstraint(
            "transition_applied = false OR apply_mode = 'APPLY'",
            name="rollback_preflight_never_applies",
        ),
        # transition_applied is true exactly when the status says so.
        CheckConstraint(
            "(transition_applied = true AND status = 'ROLLBACK_REQUESTED_APPLIED') "
            "OR (transition_applied = false AND status = 'APPLY_BLOCKED')",
            name="rollback_apply_status_consistent",
        ),
        CheckConstraint("network_calls = 0", name="rollback_apply_network_calls_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    apply_mode: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    applier_operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    resulting_activation_state: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    resulting_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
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
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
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


class KisRollbackTransitionLineageRecord(Base):
    """One P8U CRAT transition of the chain the apply observed / extended."""

    __tablename__ = "kis_rollback_transition_lineage"
    __table_args__ = (
        UniqueConstraint("apply_id", "sequence_index", name="rollback_lineage_seq_unique"),
        UniqueConstraint("apply_id", "transition_id", name="rollback_lineage_id_unique"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_rollback_transition_applies.apply_id", ondelete="RESTRICT"),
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


class KisRollbackTransitionPreflightRecord(Base):
    __tablename__ = "kis_rollback_transition_preflights"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('PREFLIGHT_PASSED', 'PREFLIGHT_BLOCKED')",
            name="rollback_preflight_outcome_valid",
        ),
        CheckConstraint("network_calls = 0", name="rollback_preflight_network_zero"),
        CheckConstraint(
            "transition_applied = false", name="rollback_preflight_transition_false"
        ),
        CheckConstraint(
            "rollback_executed = false", name="rollback_preflight_executed_false"
        ),
        CheckConstraint(
            "rollback_execution_allowed = false", name="rollback_preflight_exec_false"
        ),
        CheckConstraint(
            "ranking_replacement_allowed = false", name="rollback_preflight_ranking_false"
        ),
        CheckConstraint(
            "candidate_selection_replacement_allowed = false",
            name="rollback_preflight_selection_false",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    preflight_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    authorization_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applier_operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_still_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_within_ttl: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_state_ok: Mapped[bool] = mapped_column(Boolean, nullable=False)
    applier_is_approver: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisRollbackTransitionReviewRecord(Base):
    __tablename__ = "kis_rollback_transition_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('CONFIRM', 'DISPUTE', 'ACK')",
            name="rollback_review_decision_valid",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_rollback_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisRollbackConfirmCandidateRecord(Base):
    __tablename__ = "kis_rollback_confirm_candidates"
    __table_args__ = (
        CheckConstraint(
            "proposed_action = 'CONFIRM_ROLLBACK'", name="confirm_candidate_action_valid"
        ),
        CheckConstraint(
            "from_state = 'ROLLBACK_REQUESTED'", name="confirm_candidate_from_valid"
        ),
        CheckConstraint("to_state = 'ROLLED_BACK'", name="confirm_candidate_to_valid"),
        CheckConstraint(
            "rollback_execution_allowed = false", name="confirm_candidate_exec_false"
        ),
        CheckConstraint(
            "ranking_replacement_allowed = false", name="confirm_candidate_ranking_false"
        ),
        CheckConstraint(
            "candidate_selection_replacement_allowed = false",
            name="confirm_candidate_selection_false",
        ),
        CheckConstraint(
            "transition_applied = false", name="confirm_candidate_transition_false"
        ),
        CheckConstraint("executed = false", name="confirm_candidate_executed_false"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    confirm_candidate_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    apply_id: Mapped[str] = mapped_column(
        ForeignKey("kis_rollback_transition_applies.apply_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_review_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    reason_codes: Mapped[list] = mapped_column(JSON, nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
