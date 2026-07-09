"""P9G append-only persistence rows for P8Z rollback-authorization evidence.

Three tables: the P9C ``CFAE`` authorization evidence, the ``CFAA`` authorization
action journal (with a ``post_evidence`` flag so a later WITHDRAW / REJECT is
auditable), and the P8U ``CRAT`` transition lineage the authorization was bound to.

P8Z is a gate, never an apply, so **every** no-execution flag is pinned false here
-- including ``transition_applied`` and ``rollback_executed`` -- with
``network_calls`` == 0.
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


# P8Z authorization evidence carries 25 no-execution flags; all pinned false.
_FALSE_CHECKS = (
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
    CheckConstraint("order_intent_allowed = false", name="order_intent_false"),
    CheckConstraint("paper_order_allowed = false", name="paper_order_false"),
    CheckConstraint("oms_draft_allowed = false", name="oms_draft_false"),
    CheckConstraint("rollback_execution_allowed = false", name="rollback_execution_false"),
    # P8Z never applies a transition and never executes a rollback.
    CheckConstraint("transition_applied = false", name="transition_applied_false"),
    CheckConstraint("rollback_executed = false", name="rollback_executed_false"),
)


class KisConfirmRollbackAuthorizationRecord(Base):
    __tablename__ = "kis_confirm_rollback_authorizations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('CONFIRM_ROLLBACK_AUTHORIZED', 'AUTHORIZATION_PENDING', "
            "'AUTHORIZATION_REJECTED', 'AUTHORIZATION_WITHDRAWN', "
            "'AUTHORIZATION_EXPIRED', 'AUTHORIZATION_BLOCKED')",
            name="confirm_authorization_status_valid",
        ),
        CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name="confirm_authorization_lifecycle_valid",
        ),
        # A granted authorization must have been bound and reached the quorum.
        CheckConstraint(
            "status <> 'CONFIRM_ROLLBACK_AUTHORIZED' OR "
            "(activation_binding_verified = true AND lifecycle = 'AUTHORIZED' "
            "AND approval_count >= required_approval_count)",
            name="confirm_authorization_granted_consistent",
        ),
        CheckConstraint(
            "network_calls = 0", name="confirm_authorization_network_calls_zero"
        ),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    lifecycle: Mapped[str] = mapped_column(String(30), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    candidate_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    activation_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    approval_count: Mapped[int] = mapped_column(Integer, nullable=False)
    required_approval_count: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    first_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Immutable snapshot position: how many journal actions the evidence saw.
    # Everything else about the journal (total length, post-hoc revocation) is
    # derived at read time, so the journal may keep growing after this row exists.
    evidence_action_count: Mapped[int] = mapped_column(Integer, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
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
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    order_intent_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    paper_order_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    oms_draft_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisConfirmRollbackAuthorizationActionRecord(Base):
    """One P8Z CFAA journal action. ``post_evidence`` flags a later WITHDRAW/REJECT."""

    __tablename__ = "kis_confirm_rollback_authorization_actions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="confirm_authorization_action_valid",
        ),
        UniqueConstraint(
            "authorization_id", "sequence_index", name="confirm_authorization_seq_unique"
        ),
        UniqueConstraint(
            "authorization_id", "action_id", name="confirm_authorization_action_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey("kis_confirm_rollback_authorizations.authorization_id", ondelete="RESTRICT"),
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
    post_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisConfirmRollbackAuthorizationLineageRecord(Base):
    """One P8U CRAT transition of the chain the authorization was bound to."""

    __tablename__ = "kis_confirm_rollback_authorization_lineage"
    __table_args__ = (
        UniqueConstraint(
            "authorization_id", "sequence_index", name="rollback_auth_lineage_seq_unique"
        ),
        UniqueConstraint(
            "authorization_id", "transition_id", name="rollback_auth_lineage_id_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey("kis_confirm_rollback_authorizations.authorization_id", ondelete="RESTRICT"),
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
