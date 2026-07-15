"""Create P9U SHADOW_ACTIVE dual-write capture readiness gate tables.

Revision ID: 036_shadow_active_dual_write_capture_readiness_gate
Revises: 035_activate_shadow_transition_persistence_review
Create Date: 2026-07-15
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "036_shadow_active_dual_write_capture_readiness_gate"
down_revision: Union[str, None] = "035_activate_shadow_transition_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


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


def upgrade() -> None:
    op.create_table(
        "kis_shadow_dual_write_capture_readiness",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "readiness_id", sa.String(64), unique=True, nullable=False, index=True
        ),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("readiness_status", sa.String(60), nullable=False),
        sa.Column(
            "shadow_activation_apply_id", sa.String(64), nullable=False, index=True
        ),
        sa.Column("shadow_activation_apply_fingerprint", sa.String(64), nullable=False),
        sa.Column("shadow_activation_close_status", sa.String(60), nullable=False),
        sa.Column(
            "shadow_activation_transition_id", sa.String(64), nullable=True, index=True
        ),
        sa.Column(
            "shadow_activation_authorization_id",
            sa.String(64),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "shadow_activation_readiness_id", sa.String(64), nullable=False, index=True
        ),
        sa.Column("arm_dry_run_transition_id", sa.String(64), nullable=True),
        sa.Column(
            "designated_operator_principal_id",
            sa.String(120),
            nullable=False,
            index=True,
        ),
        sa.Column("governance_mode", sa.String(40), nullable=False),
        sa.Column("governance_proof_fingerprint", sa.String(64), nullable=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("observed_activation_state", sa.String(30), nullable=True),
        sa.Column("observed_output_mode", sa.String(30), nullable=True),
        sa.Column("observed_activation_head", sa.String(64), nullable=True),
        sa.Column("expected_activation_head", sa.String(64), nullable=True),
        sa.Column("applied_transition_is_current_head", sa.Boolean(), nullable=False),
        sa.Column("shadow_currently_active", sa.Boolean(), nullable=False),
        sa.Column(
            "live_lineage_descends_from_transition", sa.Boolean(), nullable=False
        ),
        sa.Column("live_fork_detected", sa.Boolean(), nullable=False),
        sa.Column("capture_schema_version", sa.String(20), nullable=False),
        sa.Column("shadow_output_schema_version", sa.String(20), nullable=False),
        sa.Column("comparison_schema_version", sa.String(20), nullable=False),
        sa.Column("capture_policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("capture_bound_transition_id", sa.String(64), nullable=True),
        sa.Column("capture_session_key", sa.String(120), nullable=True),
        sa.Column("minimum_observation_count", sa.Integer(), nullable=False),
        sa.Column("p9t_close_verified", sa.Boolean(), nullable=False),
        sa.Column("p8u_live_replay_verified", sa.Boolean(), nullable=False),
        sa.Column("governance_verified", sa.Boolean(), nullable=False),
        sa.Column("source_gate_verified", sa.Boolean(), nullable=False),
        sa.Column("capture_contract_verified", sa.Boolean(), nullable=False),
        sa.Column("capture_schema_verified", sa.Boolean(), nullable=False),
        sa.Column("capture_policy_verified", sa.Boolean(), nullable=False),
        sa.Column("lineage_verified", sa.Boolean(), nullable=False),
        sa.Column("capture_readiness_candidate", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *[
            sa.Column(name, sa.Boolean(), nullable=False)
            for name in _FALSE_FLAG_COLUMNS
        ],
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "readiness_status IN ("
            "'DUAL_WRITE_CAPTURE_READY_CANDIDATE', "
            "'DUAL_WRITE_CAPTURE_READINESS_BLOCKED', "
            "'DUAL_WRITE_CAPTURE_READINESS_DISPUTED')",
            name="dcre_status_valid",
        ),
        sa.CheckConstraint(
            "readiness_id LIKE 'DCRE-%'", name="dcre_readiness_id_prefix"
        ),
        sa.CheckConstraint(
            "shadow_activation_apply_id LIKE 'SATE-%'", name="dcre_apply_id_prefix"
        ),
        sa.CheckConstraint(
            "shadow_activation_authorization_id LIKE 'SHAE-%'",
            name="dcre_authorization_id_prefix",
        ),
        sa.CheckConstraint(
            "shadow_activation_readiness_id LIKE 'SARE-%'",
            name="dcre_readiness_source_id_prefix",
        ),
        sa.CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="dcre_governance_mode"
        ),
        sa.CheckConstraint(_STATUS_CONSISTENT, name="dcre_status_consistent"),
        sa.CheckConstraint("network_calls = 0", name="dcre_network_calls_zero"),
        *[
            sa.CheckConstraint(f"{name} = false", name=f"dcre_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ],
    )

    op.create_table(
        "kis_shadow_dual_write_capture_readiness_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_dual_write_capture_readiness.readiness_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("lineage_type", sa.String(60), nullable=False),
        sa.Column("lineage_id", sa.String(120), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=True),
        sa.Column("previous_lineage_id", sa.String(120), nullable=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "readiness_id", "sequence_index", name="dcre_lineage_seq_unique"
        ),
    )

    op.create_table(
        "kis_shadow_dual_write_capture_readiness_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_dual_write_capture_readiness.readiness_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("operator_principal_id", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="dcrr_review_decision_valid"
        ),
        sa.CheckConstraint("review_id LIKE 'DCRR-%'", name="dcrr_review_id_prefix"),
    )


def downgrade() -> None:
    op.drop_table("kis_shadow_dual_write_capture_readiness_reviews")
    op.drop_table("kis_shadow_dual_write_capture_readiness_lineage")
    op.drop_table("kis_shadow_dual_write_capture_readiness")
