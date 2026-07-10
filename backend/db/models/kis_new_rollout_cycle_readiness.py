"""P9L append-only persistence rows for new-rollout-cycle readiness evidence.

Three tables store the immutable readiness evidence, the normalized upstream source
lineage, and append-only operator ACK / DISPUTE reviews.

P9L is a readiness judgment, never a rollout start. ``new_rollout_started``,
``transition_applied``, ``reset_applied``, ``dry_run_armed``, ``shadow_activated``,
every ranking / candidate / order / OMS / KIS / broker permission, and
``rollback_executed`` are pinned off at the database boundary, with
``network_calls`` == 0. A ``NEW_ROLLOUT_READY_CANDIDATE`` row must additionally
observe the live P8U head at ``DISABLED`` / ``NONE`` with every replay/binding
check verified and no post-evidence authorization revocation.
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
    "new_rollout_started",
    "transition_applied",
    "reset_applied",
    "dry_run_armed",
    "shadow_activated",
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
)

_FALSE_CHECKS = tuple(
    CheckConstraint(f"{name} = false", name=f"new_rollout_{name}_false")
    for name in _FALSE_FLAG_COLUMNS
)


class KisNewRolloutCycleReadinessRecord(Base):
    __tablename__ = "kis_new_rollout_cycle_readiness"
    __table_args__ = (
        CheckConstraint(
            "readiness_status IN ('NEW_ROLLOUT_READY_CANDIDATE', "
            "'NEW_ROLLOUT_READINESS_BLOCKED', 'NEW_ROLLOUT_READINESS_DISPUTED')",
            name="new_rollout_readiness_status_valid",
        ),
        CheckConstraint(
            "readiness_id LIKE 'NRRE-%'", name="new_rollout_readiness_id_prefix"
        ),
        CheckConstraint(
            "reset_apply_id LIKE 'RSTE-%'", name="new_rollout_reset_apply_id_prefix"
        ),
        CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'",
            name="new_rollout_reset_authorization_id_prefix",
        ),
        CheckConstraint(
            "rollback_close_id LIKE 'CTAE-%'", name="new_rollout_rollback_close_id_prefix"
        ),
        CheckConstraint(
            "confirm_transition_id LIKE 'CRAT-%'",
            name="new_rollout_confirm_transition_id_prefix",
        ),
        CheckConstraint(
            "reset_transition_id IS NULL OR reset_transition_id LIKE 'CRAT-%'",
            name="new_rollout_reset_transition_id_prefix",
        ),
        # A ready candidate must observe DISABLED / NONE with every check verified,
        # a closed RESET cycle and rollback chain, and no post-evidence revocation.
        CheckConstraint(
            "readiness_status <> 'NEW_ROLLOUT_READY_CANDIDATE' OR "
            "(new_rollout_ready_candidate = true "
            "AND observed_activation_state = 'DISABLED' "
            "AND observed_output_mode = 'NONE' "
            "AND reset_transition_id IS NOT NULL "
            "AND authorization_snapshot_verified = true "
            "AND authorization_valid_at_apply = true "
            "AND activation_binding_verified = true "
            "AND reset_replay_verified = true "
            "AND rollback_close_replay_verified = true "
            "AND authorization_revoked_after_evidence = false "
            "AND reset_cycle_status = 'RESET_CYCLE_CLOSED' "
            "AND rollback_chain_close_status = 'ROLLBACK_CHAIN_CLOSED')",
            name="new_rollout_ready_candidate_consistent",
        ),
        # Blocked / disputed rows can never claim to be a ready candidate.
        CheckConstraint(
            "readiness_status = 'NEW_ROLLOUT_READY_CANDIDATE' OR "
            "new_rollout_ready_candidate = false",
            name="new_rollout_non_ready_not_candidate",
        ),
        CheckConstraint("network_calls = 0", name="new_rollout_network_zero"),
        *_FALSE_CHECKS,
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    readiness_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reset_apply_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_authorization_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    rollback_close_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    confirm_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    confirm_candidate_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rollback_apply_id: Mapped[str] = mapped_column(String(64), nullable=False)
    request_authorization_id: Mapped[str] = mapped_column(String(64), nullable=False)
    monitoring_candidate_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    summary_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    reset_transition_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confirm_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_transition_id: Mapped[str] = mapped_column(String(64), nullable=False)
    adoption_id: Mapped[str] = mapped_column(String(64), nullable=False)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_activation_state: Mapped[str] = mapped_column(String(30), nullable=False)
    observed_output_mode: Mapped[str] = mapped_column(String(30), nullable=False)
    reset_cycle_status: Mapped[str] = mapped_column(String(40), nullable=False)
    rollback_chain_close_status: Mapped[str] = mapped_column(String(40), nullable=False)
    authorization_snapshot_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_valid_at_apply: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_currently_expired: Mapped[bool] = mapped_column(Boolean, nullable=False)
    authorization_revoked_after_evidence: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    revoking_action_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    revoking_action_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    activation_binding_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reset_replay_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollback_close_replay_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    new_rollout_ready_candidate: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    new_rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    reset_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dry_run_armed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_activated: Mapped[bool] = mapped_column(Boolean, nullable=False)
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
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisNewRolloutCycleReadinessLineageRecord(Base):
    """One normalized upstream source lineage row of a readiness evidence."""

    __tablename__ = "kis_new_rollout_cycle_readiness_lineage"
    __table_args__ = (
        CheckConstraint(
            "lineage_type IN ('P9J_RESET_CLOSE', 'P9I_RESET_APPLY', "
            "'P9K_RESET_AUTHORIZATION', 'P9E_ROLLBACK_CLOSE', "
            "'P9C_CONFIRM_AUTHORIZATION', 'P9B_CONFIRM_CANDIDATE', "
            "'P9A_ROLLBACK_APPLY', 'P8Z_REQUEST_AUTHORIZATION', "
            "'P8Y_MONITORING_CANDIDATE', 'P8X_MONITORING_SUMMARY', "
            "'P8U_RESET_TRANSITION', 'P8U_CONFIRM_TRANSITION')",
            name="new_rollout_lineage_type_valid",
        ),
        UniqueConstraint(
            "readiness_id", "sequence_index", name="new_rollout_lineage_seq_unique"
        ),
        UniqueConstraint(
            "readiness_id", "lineage_type", name="new_rollout_lineage_type_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey("kis_new_rollout_cycle_readiness.readiness_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_type: Mapped[str] = mapped_column(String(40), nullable=False)
    lineage_id: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_lineage_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisNewRolloutCycleReadinessReviewRecord(Base):
    """Append-only operator ACK / DISPUTE review of a readiness evidence."""

    __tablename__ = "kis_new_rollout_cycle_readiness_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="new_rollout_review_decision_valid"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey("kis_new_rollout_cycle_readiness.readiness_id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    operator_name: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
