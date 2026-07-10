"""P9K append-only persistence rows for P9H RESET authorization evidence.

Three tables store the P9H ``RSAE`` evidence, the ``RSAA`` authorization action
journal, and the P8U ``CRAT`` transition lineage the authorization was bound to.

P9H is a gate, never an apply, so ``reset_applied``, ``transition_applied``,
``rollback_executed``, ranking replacement, order / OMS / KIS / broker paths, and
network calls are pinned off at the database boundary.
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


_FALSE_CHECKS = (
    CheckConstraint("reset_applied = false", name="reset_applied_false"),
    CheckConstraint("transition_applied = false", name="transition_applied_false"),
    CheckConstraint("rollback_executed = false", name="rollback_executed_false"),
    CheckConstraint(
        "rollback_execution_allowed = false", name="rollback_execution_allowed_false"
    ),
    CheckConstraint(
        "ranking_replacement_allowed = false", name="ranking_replacement_false"
    ),
    CheckConstraint(
        "candidate_selection_replacement_allowed = false",
        name="candidate_selection_replacement_false",
    ),
    CheckConstraint(
        "adopted_ranking_authoritative = false",
        name="adopted_ranking_authoritative_false",
    ),
    CheckConstraint(
        "target_weight_replacement_allowed = false",
        name="target_weight_replacement_false",
    ),
    CheckConstraint("order_intent_allowed = false", name="order_intent_false"),
    CheckConstraint(
        "target_order_path_allowed = false", name="target_order_path_false"
    ),
    CheckConstraint("oms_submit_allowed = false", name="oms_submit_false"),
    CheckConstraint("broker_order_allowed = false", name="broker_order_false"),
    CheckConstraint("kis_path_allowed = false", name="kis_path_allowed_false"),
)


class KisResetAuthorizationRecord(Base):
    __tablename__ = "kis_reset_authorization"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RESET_AUTHORIZED', 'AUTHORIZATION_PENDING', "
            "'AUTHORIZATION_PARTIALLY_APPROVED', 'AUTHORIZATION_REJECTED', "
            "'AUTHORIZATION_WITHDRAWN', 'AUTHORIZATION_EXPIRED', "
            "'AUTHORIZATION_BLOCKED')",
            name="reset_authorization_status_valid",
        ),
        CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name="reset_authorization_lifecycle_valid",
        ),
        CheckConstraint(
            "status <> 'RESET_AUTHORIZED' OR "
            "(activation_binding_verified = true AND chain_close_verified = true "
            "AND reset_authorized = true AND lifecycle = 'AUTHORIZED' "
            "AND approval_count >= required_approvals "
            "AND observed_activation_state = 'ROLLED_BACK' "
            "AND observed_output_mode = 'NONE' "
            "AND proposed_action = 'RESET' "
            "AND from_state = 'ROLLED_BACK' AND to_state = 'DISABLED')",
            name="reset_authorization_granted_consistent",
        ),
        CheckConstraint("network_calls = 0", name="reset_authorization_network_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    lifecycle: Mapped[str] = mapped_column(String(30), nullable=False)
    close_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    close_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_authorization_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    confirm_candidate_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_activation_transition_id: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    current_activation_transition_id: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    proposed_action: Mapped[str] = mapped_column(String(30), nullable=False)
    from_state: Mapped[str] = mapped_column(String(30), nullable=False)
    to_state: Mapped[str] = mapped_column(String(30), nullable=False)
    approval_count: Mapped[int] = mapped_column(Integer, nullable=False)
    required_approvals: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    withdrawn_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    first_approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    chain_close_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reset_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    evidence_action_count: Mapped[int] = mapped_column(Integer, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    reset_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_executed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_execution_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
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
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisResetAuthorizationActionRecord(Base):
    """One P9H RSAA action. ``post_evidence`` flags later WITHDRAW/REJECT rows."""

    __tablename__ = "kis_reset_authorization_actions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="reset_authorization_action_valid",
        ),
        UniqueConstraint(
            "authorization_id", "sequence_index", name="reset_auth_action_seq_unique"
        ),
        UniqueConstraint(
            "authorization_id", "action_id", name="reset_auth_action_id_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey("kis_reset_authorization.authorization_id", ondelete="RESTRICT"),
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
    post_evidence: Mapped[bool] = mapped_column(Boolean, nullable=False, index=True)
    action_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisResetAuthorizationLineageRecord(Base):
    """One P8U CRAT transition of the chain the RESET authorization was bound to."""

    __tablename__ = "kis_reset_authorization_activation_lineage"
    __table_args__ = (
        UniqueConstraint(
            "authorization_id", "sequence_index", name="reset_auth_lineage_seq_unique"
        ),
        UniqueConstraint(
            "authorization_id", "transition_id", name="reset_auth_lineage_id_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    authorization_id: Mapped[str] = mapped_column(
        ForeignKey("kis_reset_authorization.authorization_id", ondelete="RESTRICT"),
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
