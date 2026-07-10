"""Create P9K RESET authorization persistence-review tables.

Revision ID: 030_reset_authorization_persistence_review
Revises: 029_reset_transition_persistence_review
Create Date: 2026-07-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "030_reset_authorization_persistence_review"
down_revision: Union[str, None] = "029_reset_transition_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_AUTH = "ck_kis_reset_authorization"
_ACTION = "ck_kis_reset_authorization_actions"

_FALSE_FLAG_COLUMNS = (
    "reset_applied",
    "transition_applied",
    "rollback_executed",
    "rollback_execution_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "target_order_path_allowed",
    "oms_submit_allowed",
    "broker_order_allowed",
    "kis_path_allowed",
)

_FALSE_CHECK_NAMES = {
    "reset_applied": "reset_applied_false",
    "transition_applied": "transition_applied_false",
    "rollback_executed": "rollback_executed_false",
    "rollback_execution_allowed": "rollback_execution_allowed_false",
    "ranking_replacement_allowed": "ranking_replacement_false",
    "candidate_selection_replacement_allowed": "candidate_selection_replacement_false",
    "adopted_ranking_authoritative": "adopted_ranking_authoritative_false",
    "target_weight_replacement_allowed": "target_weight_replacement_false",
    "order_intent_allowed": "order_intent_false",
    "target_order_path_allowed": "target_order_path_false",
    "oms_submit_allowed": "oms_submit_false",
    "broker_order_allowed": "broker_order_false",
    "kis_path_allowed": "kis_path_allowed_false",
}


def upgrade() -> None:
    op.create_table(
        "kis_reset_authorization",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("authorization_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("lifecycle", sa.String(30), nullable=False),
        sa.Column("close_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("close_fingerprint", sa.String(64), nullable=False),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("source_activation_transition_id", sa.String(64), nullable=False),
        sa.Column("current_activation_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("observed_activation_state", sa.String(30), nullable=False),
        sa.Column("observed_output_mode", sa.String(30), nullable=False),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("from_state", sa.String(30), nullable=False),
        sa.Column("to_state", sa.String(30), nullable=False),
        sa.Column("approval_count", sa.Integer(), nullable=False),
        sa.Column("required_approvals", sa.Integer(), nullable=False),
        sa.Column("rejected_by", sa.String(120), nullable=True),
        sa.Column("withdrawn_by", sa.String(120), nullable=True),
        sa.Column("first_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("chain_close_verified", sa.Boolean(), nullable=False),
        sa.Column("reset_authorized", sa.Boolean(), nullable=False),
        sa.Column("evidence_action_count", sa.Integer(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('RESET_AUTHORIZED', 'AUTHORIZATION_PENDING', "
            "'AUTHORIZATION_PARTIALLY_APPROVED', 'AUTHORIZATION_REJECTED', "
            "'AUTHORIZATION_WITHDRAWN', 'AUTHORIZATION_EXPIRED', "
            "'AUTHORIZATION_BLOCKED')",
            name=f"{_AUTH}_reset_authorization_status_valid",
        ),
        sa.CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name=f"{_AUTH}_reset_authorization_lifecycle_valid",
        ),
        sa.CheckConstraint(
            "status <> 'RESET_AUTHORIZED' OR "
            "(activation_binding_verified = true AND chain_close_verified = true "
            "AND reset_authorized = true AND lifecycle = 'AUTHORIZED' "
            "AND approval_count >= required_approvals "
            "AND observed_activation_state = 'ROLLED_BACK' "
            "AND observed_output_mode = 'NONE' "
            "AND proposed_action = 'RESET' "
            "AND from_state = 'ROLLED_BACK' AND to_state = 'DISABLED')",
            name=f"{_AUTH}_reset_authorization_granted_consistent",
        ),
        sa.CheckConstraint("network_calls = 0", name=f"{_AUTH}_network_zero"),
        *(
            sa.CheckConstraint(
                f"{name} = false", name=f"{_AUTH}_{_FALSE_CHECK_NAMES[name]}"
            )
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_reset_authorization_actions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey("kis_reset_authorization.authorization_id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("action_id", sa.String(64), nullable=False),
        sa.Column("previous_action_id", sa.String(64), nullable=True),
        sa.Column("close_apply_id", sa.String(64), nullable=False),
        sa.Column("close_fingerprint", sa.String(64), nullable=False),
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
            name=f"{_ACTION}_reset_authorization_action_valid",
        ),
        sa.UniqueConstraint(
            "authorization_id", "sequence_index", name="reset_auth_action_seq_unique"
        ),
        sa.UniqueConstraint(
            "authorization_id", "action_id", name="reset_auth_action_id_unique"
        ),
    )

    op.create_table(
        "kis_reset_authorization_activation_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey("kis_reset_authorization.authorization_id", ondelete="RESTRICT"),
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
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("transition_fingerprint", sa.String(64), nullable=False),
        sa.Column("transition_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "authorization_id", "sequence_index", name="reset_auth_lineage_seq_unique"
        ),
        sa.UniqueConstraint(
            "authorization_id", "transition_id", name="reset_auth_lineage_id_unique"
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_reset_authorization_activation_lineage")
    op.drop_table("kis_reset_authorization_actions")
    op.drop_table("kis_reset_authorization")
