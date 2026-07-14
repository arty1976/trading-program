"""Create P9O ARM_DRY_RUN transition persistence review tables.

Revision ID: 032_arm_dry_run_transition_persistence_review
Revises: 031_new_rollout_cycle_readiness_gate
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "032_arm_dry_run_transition_persistence_review"
down_revision: Union[str, None] = "031_new_rollout_cycle_readiness_gate"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_APPLY = "ck_kis_arm_dry_run_transition_applies"

_FALSE_FLAG_COLUMNS = (
    "rollout_started",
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
        "kis_arm_dry_run_transition_applies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("apply_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("authorization_fingerprint", sa.String(64), nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False, index=True),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("reset_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_authorization_id", sa.String(64), nullable=False),
        sa.Column("rollback_close_id", sa.String(64), nullable=False),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("source_reset_transition_id", sa.String(64), nullable=False),
        sa.Column("source_confirm_transition_id", sa.String(64), nullable=False),
        sa.Column("observed_pre_apply_head", sa.String(64), nullable=True),
        sa.Column("applied_transition_id", sa.String(64), nullable=True, index=True),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("applier_operator_name", sa.String(120), nullable=False),
        sa.Column("approver_ids", sa.JSON(), nullable=False),
        sa.Column("observed_pre_apply_state", sa.String(30), nullable=False),
        sa.Column("observed_pre_apply_output_mode", sa.String(30), nullable=False),
        sa.Column("resulting_activation_state", sa.String(30), nullable=True),
        sa.Column("resulting_output_mode", sa.String(30), nullable=True),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("proposed_from_state", sa.String(30), nullable=False),
        sa.Column("proposed_to_state", sa.String(30), nullable=False),
        sa.Column("authorization_still_authorized", sa.Boolean(), nullable=False),
        sa.Column("authorization_within_ttl", sa.Boolean(), nullable=False),
        sa.Column("authorization_journal_replay_verified", sa.Boolean(), nullable=False),
        sa.Column("readiness_verified", sa.Boolean(), nullable=False),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("lineage_verified", sa.Boolean(), nullable=False),
        sa.Column("source_state_ok", sa.Boolean(), nullable=False),
        sa.Column("head_is_reset", sa.Boolean(), nullable=False),
        sa.Column("previous_is_confirm_rollback", sa.Boolean(), nullable=False),
        sa.Column("source_gate_verified", sa.Boolean(), nullable=False),
        sa.Column("applier_is_approver", sa.Boolean(), nullable=False),
        sa.Column("transition_applied", sa.Boolean(), nullable=False),
        sa.Column("arm_dry_run_applied", sa.Boolean(), nullable=False),
        sa.Column("dry_run_armed", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("source_gate_json", sa.JSON(), nullable=True),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('ARM_DRY_RUN_APPLIED', 'ARM_DRY_RUN_APPLY_BLOCKED')",
            name=f"{_APPLY}_status_valid",
        ),
        sa.CheckConstraint("apply_id LIKE 'ADTE-%'", name=f"{_APPLY}_apply_prefix"),
        sa.CheckConstraint(
            "authorization_id LIKE 'NSAE-%'", name=f"{_APPLY}_auth_prefix"
        ),
        sa.CheckConstraint(
            "readiness_id LIKE 'NRRE-%'", name=f"{_APPLY}_readiness_prefix"
        ),
        sa.CheckConstraint(
            "reset_apply_id LIKE 'RSTE-%'", name=f"{_APPLY}_reset_apply_prefix"
        ),
        sa.CheckConstraint(
            "source_reset_transition_id LIKE 'CRAT-%'",
            name=f"{_APPLY}_reset_transition_prefix",
        ),
        sa.CheckConstraint(
            "source_confirm_transition_id LIKE 'CRAT-%'",
            name=f"{_APPLY}_confirm_transition_prefix",
        ),
        sa.CheckConstraint(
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
            name=f"{_APPLY}_status_consistent",
        ),
        sa.CheckConstraint("network_calls = 0", name=f"{_APPLY}_network_zero"),
        *(
            sa.CheckConstraint(f"{name} = false", name=f"adte_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_arm_dry_run_transition_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"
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
            "apply_id", "sequence_index", name="adte_lineage_seq_unique"
        ),
        sa.UniqueConstraint(
            "apply_id", "transition_id", name="adte_lineage_id_unique"
        ),
    )

    op.create_table(
        "kis_arm_dry_run_authorization_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"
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
        sa.Column("action_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name="ck_kis_adte_authorization_action_valid",
        ),
        sa.UniqueConstraint("apply_id", "sequence_index", name="adte_auth_seq_unique"),
        sa.UniqueConstraint("apply_id", "action_id", name="adte_auth_id_unique"),
    )

    op.create_table(
        "kis_arm_dry_run_transition_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_arm_dry_run_transition_applies.apply_id", ondelete="RESTRICT"
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')",
            name="ck_kis_adte_review_decision_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_arm_dry_run_transition_reviews")
    op.drop_table("kis_arm_dry_run_authorization_lineage")
    op.drop_table("kis_arm_dry_run_transition_lineage")
    op.drop_table("kis_arm_dry_run_transition_applies")
