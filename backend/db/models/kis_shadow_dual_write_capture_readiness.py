"""P9U append-only SHADOW_ACTIVE dual-write capture readiness rows.

Three tables: the readiness evidence row, its normalized source lineage, and
append-only ACK/DISPUTE reviews. Every capture-execution, ranking-replacement, and
order/OMS/KIS flag is pinned false by DB CHECK, ``network_calls`` is zero, and only a
``DUAL_WRITE_CAPTURE_READY_CANDIDATE`` row may claim ``capture_readiness_candidate`` --
and only while observed live P8U is ``SHADOW_ACTIVE`` / ``DUAL_WRITE_SHADOW`` with the
applied P9S CRAT as the current head. Readiness is not authorization and not execution.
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
    "activate_shadow_applied",
    "capture_authorized",
    "capture_started",
    "capture_session_started",
    "capture_execution_started",
    "dual_write_capture_started",
    "capture_manifest_appended",
    "capture_dataset_written",
    "capture_file_written",
    "shadow_output_consumed",
    "comparison_started",
    "comparison_completed",
    "p8v_called",
    "p8w_called",
    "rollout_started",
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


def _false_check_name(column: str) -> str:
    return f"dcre_{column}_false"


_STATUS_CONSISTENT = (
    "(readiness_status = 'DUAL_WRITE_CAPTURE_READY_CANDIDATE' "
    "AND capture_readiness_candidate = true "
    "AND observed_activation_state = 'SHADOW_ACTIVE' "
    "AND observed_output_mode = 'DUAL_WRITE_SHADOW' "
    "AND applied_transition_is_current_head = true "
    "AND shadow_currently_active = true "
    "AND live_lineage_descends_from_transition = true "
    "AND live_fork_detected = false "
    "AND p9t_close_verified = true "
    "AND p8u_live_replay_verified = true "
    "AND governance_verified = true "
    "AND source_gate_verified = true "
    "AND capture_contract_verified = true "
    "AND capture_schema_verified = true "
    "AND capture_policy_verified = true "
    "AND lineage_verified = true "
    "AND shadow_activation_transition_id IS NOT NULL "
    "AND observed_activation_head = shadow_activation_transition_id "
    "AND capture_bound_transition_id = shadow_activation_transition_id "
    "AND capture_policy_fingerprint IS NOT NULL) OR "
    "(readiness_status IN ("
    "'DUAL_WRITE_CAPTURE_READINESS_BLOCKED', "
    "'DUAL_WRITE_CAPTURE_READINESS_DISPUTED') "
    "AND capture_readiness_candidate = false)"
)


class KisShadowDualWriteCaptureReadinessRecord(Base):
    __tablename__ = "kis_shadow_dual_write_capture_readiness"
    __table_args__ = (
        CheckConstraint(
            "readiness_status IN ("
            "'DUAL_WRITE_CAPTURE_READY_CANDIDATE', "
            "'DUAL_WRITE_CAPTURE_READINESS_BLOCKED', "
            "'DUAL_WRITE_CAPTURE_READINESS_DISPUTED')",
            name="dcre_status_valid",
        ),
        CheckConstraint("readiness_id LIKE 'DCRE-%'", name="dcre_readiness_id_prefix"),
        CheckConstraint(
            "shadow_activation_apply_id LIKE 'SATE-%'", name="dcre_apply_id_prefix"
        ),
        CheckConstraint(
            "shadow_activation_authorization_id LIKE 'SHAE-%'",
            name="dcre_authorization_id_prefix",
        ),
        CheckConstraint(
            "shadow_activation_readiness_id LIKE 'SARE-%'",
            name="dcre_readiness_source_id_prefix",
        ),
        CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="dcre_governance_mode"
        ),
        CheckConstraint(_STATUS_CONSISTENT, name="dcre_status_consistent"),
        CheckConstraint("network_calls = 0", name="dcre_network_calls_zero"),
        *[
            CheckConstraint(f"{name} = false", name=_false_check_name(name))
            for name in _FALSE_FLAG_COLUMNS
        ],
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    readiness_status: Mapped[str] = mapped_column(String(60), nullable=False)
    shadow_activation_apply_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    shadow_activation_apply_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    shadow_activation_close_status: Mapped[str] = mapped_column(String(60), nullable=False)
    shadow_activation_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, index=True
    )
    shadow_activation_authorization_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    shadow_activation_readiness_id: Mapped[str] = mapped_column(
        String(64), nullable=False, index=True
    )
    arm_dry_run_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    designated_operator_principal_id: Mapped[str] = mapped_column(
        String(120), nullable=False, index=True
    )
    governance_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    governance_proof_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    adoption_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_gate_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    policy_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    observed_activation_state: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    observed_output_mode: Mapped[str | None] = mapped_column(String(30), nullable=True)
    observed_activation_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expected_activation_head: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_transition_is_current_head: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    shadow_currently_active: Mapped[bool] = mapped_column(Boolean, nullable=False)
    live_lineage_descends_from_transition: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    live_fork_detected: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    shadow_output_schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    comparison_schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    capture_policy_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    capture_bound_transition_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    capture_session_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    minimum_observation_count: Mapped[int] = mapped_column(Integer, nullable=False)
    p9t_close_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    p8u_live_replay_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    governance_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    source_gate_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_contract_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_schema_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_policy_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    lineage_verified: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_readiness_candidate: Mapped[bool] = mapped_column(Boolean, nullable=False)
    output_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    network_calls: Mapped[int] = mapped_column(Integer, nullable=False)
    transition_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    activate_shadow_applied: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_authorized: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_session_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_execution_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    dual_write_capture_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_manifest_appended: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_dataset_written: Mapped[bool] = mapped_column(Boolean, nullable=False)
    capture_file_written: Mapped[bool] = mapped_column(Boolean, nullable=False)
    shadow_output_consumed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    comparison_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    comparison_completed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    p8v_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    p8w_called: Mapped[bool] = mapped_column(Boolean, nullable=False)
    rollout_started: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_application_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ranking_replacement_allowed: Mapped[bool] = mapped_column(Boolean, nullable=False)
    candidate_selection_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
    adopted_ranking_authoritative: Mapped[bool] = mapped_column(Boolean, nullable=False)
    target_weight_replacement_allowed: Mapped[bool] = mapped_column(
        Boolean, nullable=False
    )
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
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowDualWriteCaptureReadinessLineageRecord(Base):
    __tablename__ = "kis_shadow_dual_write_capture_readiness_lineage"
    __table_args__ = (
        UniqueConstraint(
            "readiness_id", "sequence_index", name="dcre_lineage_seq_unique"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_dual_write_capture_readiness.readiness_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    sequence_index: Mapped[int] = mapped_column(Integer, nullable=False)
    lineage_type: Mapped[str] = mapped_column(String(60), nullable=False)
    lineage_id: Mapped[str] = mapped_column(String(120), nullable=False)
    fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    previous_lineage_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    schema_version: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class KisShadowDualWriteCaptureReadinessReviewRecord(Base):
    __tablename__ = "kis_shadow_dual_write_capture_readiness_reviews"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="dcrr_review_decision_valid"
        ),
        CheckConstraint("review_id LIKE 'DCRR-%'", name="dcrr_review_id_prefix"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    readiness_id: Mapped[str] = mapped_column(
        ForeignKey(
            "kis_shadow_dual_write_capture_readiness.readiness_id", ondelete="RESTRICT"
        ),
        nullable=False,
        index=True,
    )
    operator_principal_id: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(String(20), nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
