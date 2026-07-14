"""Create P9P new-rollout start authorization persistence-review tables.

Revision ID: 033_new_rollout_start_authorization_persistence_review
Revises: 032_arm_dry_run_transition_persistence_review
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "033_new_rollout_start_authorization_persistence_review"
down_revision: Union[str, None] = "032_arm_dry_run_transition_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_AUTH = "ck_kis_new_rollout_start_authorization"
_ACTION = "ck_kis_new_rollout_start_authorization_actions"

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


def upgrade() -> None:
    op.create_table(
        "kis_new_rollout_start_authorization",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("authorization_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(50), nullable=False),
        sa.Column("lifecycle", sa.String(30), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False, index=True),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("reset_close_id", sa.String(64), nullable=False),
        sa.Column("reset_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("rollback_close_id", sa.String(64), nullable=False),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_transition_id", sa.String(64), nullable=True),
        sa.Column("confirm_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("observed_activation_state", sa.String(30), nullable=False),
        sa.Column("observed_output_mode", sa.String(30), nullable=False),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("proposed_from_state", sa.String(30), nullable=False),
        sa.Column("proposed_to_state", sa.String(30), nullable=False),
        sa.Column("approval_count", sa.Integer(), nullable=False),
        sa.Column("required_approvals", sa.Integer(), nullable=False),
        sa.Column("approver_ids", sa.JSON(), nullable=False),
        sa.Column("first_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_by", sa.String(120), nullable=True),
        sa.Column("withdrawn_by", sa.String(120), nullable=True),
        sa.Column("readiness_verified", sa.Boolean(), nullable=False),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("lineage_verified", sa.Boolean(), nullable=False),
        sa.Column("start_authorized", sa.Boolean(), nullable=False),
        sa.Column("snapshot_prefix_length", sa.Integer(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("authorization_id LIKE 'NSAE-%'", name=f"{_AUTH}_id_prefix"),
        sa.CheckConstraint(
            "readiness_id LIKE 'NRRE-%'", name=f"{_AUTH}_readiness_id_prefix"
        ),
        sa.CheckConstraint(
            "reset_apply_id LIKE 'RSTE-%'", name=f"{_AUTH}_reset_apply_prefix"
        ),
        sa.CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'",
            name=f"{_AUTH}_reset_authorization_prefix",
        ),
        sa.CheckConstraint(
            "status IN ('NEW_ROLLOUT_START_AUTHORIZED', "
            "'AUTHORIZATION_PENDING', 'AUTHORIZATION_PARTIALLY_APPROVED', "
            "'AUTHORIZATION_REJECTED', 'AUTHORIZATION_WITHDRAWN', "
            "'AUTHORIZATION_EXPIRED', 'AUTHORIZATION_BLOCKED')",
            name=f"{_AUTH}_status_valid",
        ),
        sa.CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name=f"{_AUTH}_lifecycle_valid",
        ),
        sa.CheckConstraint(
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
            name=f"{_AUTH}_authorized_consistent",
        ),
        sa.CheckConstraint("network_calls = 0", name=f"{_AUTH}_network_calls_zero"),
        *(
            sa.CheckConstraint(f"{name} = false", name=f"{_AUTH}_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_new_rollout_start_authorization_actions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_new_rollout_start_authorization.authorization_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("action_id", sa.String(64), nullable=False),
        sa.Column("previous_action_id", sa.String(64), nullable=True),
        sa.Column("readiness_id", sa.String(64), nullable=False),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action_fingerprint", sa.String(64), nullable=False),
        sa.Column("post_evidence", sa.Boolean(), nullable=False, index=True),
        sa.Column("action_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name=f"{_ACTION}_action_valid",
        ),
        sa.CheckConstraint("action_id LIKE 'NSAA-%'", name=f"{_ACTION}_id_prefix"),
        sa.UniqueConstraint("authorization_id", "sequence_index", name="nsaa_seq_unique"),
        sa.UniqueConstraint("authorization_id", "action_id", name="nsaa_id_unique"),
    )

    op.create_table(
        "kis_new_rollout_start_authorization_activation_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_new_rollout_start_authorization.authorization_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("transition_id", sa.String(64), nullable=False),
        sa.Column("previous_transition_id", sa.String(64), nullable=True),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("from_state", sa.String(30), nullable=False),
        sa.Column("to_state", sa.String(30), nullable=False),
        sa.Column("output_mode", sa.String(30), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("transition_fingerprint", sa.String(64), nullable=False),
        sa.Column("transition_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "authorization_id", "sequence_index", name="nsae_activation_seq_unique"
        ),
        sa.UniqueConstraint(
            "authorization_id", "transition_id", name="nsae_activation_id_unique"
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_new_rollout_start_authorization_activation_lineage")
    op.drop_table("kis_new_rollout_start_authorization_actions")
    op.drop_table("kis_new_rollout_start_authorization")
