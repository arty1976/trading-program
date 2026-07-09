"""Create P9G confirm-rollback authorization persistence-review tables.

Revision ID: 028_confirm_authorization_persistence_review
Revises: 027_rollback_authorization_persistence_review
Create Date: 2026-07-08
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "028_confirm_authorization_persistence_review"
down_revision: Union[str, None] = "027_rollback_authorization_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_AUTH = "ck_kis_confirm_rollback_authorizations"
_ACTION = "ck_kis_confirm_rollback_authorization_actions"

# P8Z is a gate, never an apply: transition_applied and rollback_executed are pinned too.
_FALSE_FLAG_COLUMNS = (
    "virtual_execution_allowed",
    "order_submission_allowed",
    "hashkey_allowed",
    "signing_allowed",
    "cash_order_allowed",
    "oms_submit_allowed",
    "submitted",
    "order_endpoint_called",
    "signing_endpoint_called",
    "cash_order_endpoint_called",
    "oms_submit_attempted",
    "live_auto_enabled",
    "kis_real_order_enabled",
    "kis_path_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
    "rollback_execution_allowed",
    "transition_applied",
    "rollback_executed",
)

_FALSE_CHECK_NAMES = {
    "virtual_execution_allowed": "virtual_execution_false",
    "order_submission_allowed": "order_submission_false",
    "hashkey_allowed": "hashkey_allowed_false",
    "signing_allowed": "signing_allowed_false",
    "cash_order_allowed": "cash_order_allowed_false",
    "oms_submit_allowed": "oms_submit_allowed_false",
    "submitted": "submitted_false",
    "order_endpoint_called": "order_endpoint_false",
    "signing_endpoint_called": "signing_endpoint_false",
    "cash_order_endpoint_called": "cash_order_endpoint_false",
    "oms_submit_attempted": "oms_submit_false",
    "live_auto_enabled": "live_auto_false",
    "kis_real_order_enabled": "kis_real_order_false",
    "kis_path_allowed": "kis_path_allowed_false",
    "ranking_application_allowed": "ranking_application_false",
    "ranking_replacement_allowed": "ranking_replacement_false",
    "candidate_selection_replacement_allowed": "candidate_selection_replacement_false",
    "adopted_ranking_authoritative": "adopted_ranking_authoritative_false",
    "target_weight_replacement_allowed": "target_weight_replacement_false",
    "order_intent_allowed": "order_intent_false",
    "paper_order_allowed": "paper_order_false",
    "oms_draft_allowed": "oms_draft_false",
    "rollback_execution_allowed": "rollback_execution_false",
    "transition_applied": "transition_applied_false",
    "rollback_executed": "rollback_executed_false",
}


def upgrade() -> None:
    op.create_table(
        "kis_confirm_rollback_authorizations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("authorization_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("lifecycle", sa.String(30), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("candidate_fingerprint", sa.String(64), nullable=False),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("source_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("activation_state", sa.String(30), nullable=False),
        sa.Column("activation_output_mode", sa.String(30), nullable=False),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("approval_count", sa.Integer(), nullable=False),
        sa.Column("required_approval_count", sa.Integer(), nullable=False),
        sa.Column("rejected_by", sa.String(120), nullable=True),
        sa.Column("withdrawn_by", sa.String(120), nullable=True),
        sa.Column("first_approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("evidence_action_count", sa.Integer(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('CONFIRM_ROLLBACK_AUTHORIZED', 'AUTHORIZATION_PENDING', "
            "'AUTHORIZATION_REJECTED', 'AUTHORIZATION_WITHDRAWN', "
            "'AUTHORIZATION_EXPIRED', 'AUTHORIZATION_BLOCKED')",
            name=f"{_AUTH}_confirm_authorization_status_valid",
        ),
        sa.CheckConstraint(
            "lifecycle IN ('PENDING', 'PARTIALLY_APPROVED', 'AUTHORIZED', "
            "'REJECTED', 'WITHDRAWN')",
            name=f"{_AUTH}_confirm_authorization_lifecycle_valid",
        ),
        sa.CheckConstraint(
            "status <> 'CONFIRM_ROLLBACK_AUTHORIZED' OR "
            "(activation_binding_verified = true AND lifecycle = 'AUTHORIZED' "
            "AND approval_count >= required_approval_count)",
            name=f"{_AUTH}_confirm_authorization_granted_consistent",
        ),
        sa.CheckConstraint(
            "network_calls = 0", name=f"{_AUTH}_confirm_authorization_network_calls_zero"
        ),
        *(
            sa.CheckConstraint(
                f"{name} = false", name=f"{_AUTH}_{_FALSE_CHECK_NAMES[name]}"
            )
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_confirm_rollback_authorization_actions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_confirm_rollback_authorizations.authorization_id", ondelete="RESTRICT"
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("action_id", sa.String(64), nullable=False),
        sa.Column("previous_action_id", sa.String(64), nullable=True),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False),
        sa.Column("candidate_fingerprint", sa.String(64), nullable=False),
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
            name=f"{_ACTION}_confirm_authorization_action_valid",
        ),
        sa.UniqueConstraint(
            "authorization_id", "sequence_index", name="confirm_authorization_seq_unique"
        ),
        sa.UniqueConstraint(
            "authorization_id", "action_id", name="confirm_authorization_action_unique"
        ),
    )

    op.create_table(
        "kis_confirm_rollback_authorization_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "authorization_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_confirm_rollback_authorizations.authorization_id", ondelete="RESTRICT"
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
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("transition_fingerprint", sa.String(64), nullable=False),
        sa.Column("transition_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "authorization_id", "sequence_index", name="rollback_auth_lineage_seq_unique"
        ),
        sa.UniqueConstraint(
            "authorization_id", "transition_id", name="rollback_auth_lineage_id_unique"
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_confirm_rollback_authorization_lineage")
    op.drop_table("kis_confirm_rollback_authorization_actions")
    op.drop_table("kis_confirm_rollback_authorizations")
