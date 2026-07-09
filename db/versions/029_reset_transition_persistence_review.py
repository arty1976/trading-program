"""Create P9J RESET transition persistence-review tables.

Revision ID: 029_reset_transition_persistence_review
Revises: 028_confirm_authorization_persistence_review
Create Date: 2026-07-09
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "029_reset_transition_persistence_review"
down_revision: Union[str, None] = "028_confirm_authorization_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_APPLY = "ck_kis_reset_transition_applies"
_AUTH = "ck_kis_reset_authorization_lineage"
_REVIEW = "ck_kis_reset_transition_reviews"

_FALSE_FLAG_COLUMNS = (
    "rollback_executed",
    "rollback_execution_allowed",
    "ranking_application_allowed",
    "ranking_replacement_allowed",
    "candidate_selection_replacement_allowed",
    "adopted_ranking_authoritative",
    "target_weight_replacement_allowed",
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
    "order_intent_allowed",
    "paper_order_allowed",
    "oms_draft_allowed",
)

_FALSE_CHECK_NAMES = {
    "rollback_executed": "reset_apply_rollback_executed_false",
    "rollback_execution_allowed": "reset_apply_rollback_execution_false",
    "ranking_application_allowed": "reset_apply_ranking_application_false",
    "ranking_replacement_allowed": "reset_apply_ranking_replacement_false",
    "candidate_selection_replacement_allowed": (
        "reset_apply_candidate_selection_replacement_false"
    ),
    "adopted_ranking_authoritative": (
        "reset_apply_adopted_ranking_authoritative_false"
    ),
    "target_weight_replacement_allowed": "reset_apply_target_weight_replacement_false",
    "virtual_execution_allowed": "reset_apply_virtual_execution_false",
    "order_submission_allowed": "reset_apply_order_submission_false",
    "hashkey_allowed": "reset_apply_hashkey_allowed_false",
    "signing_allowed": "reset_apply_signing_allowed_false",
    "cash_order_allowed": "reset_apply_cash_order_allowed_false",
    "oms_submit_allowed": "reset_apply_oms_submit_allowed_false",
    "submitted": "reset_apply_submitted_false",
    "order_endpoint_called": "reset_apply_order_endpoint_false",
    "signing_endpoint_called": "reset_apply_signing_endpoint_false",
    "cash_order_endpoint_called": "reset_apply_cash_order_endpoint_false",
    "oms_submit_attempted": "reset_apply_oms_submit_false",
    "live_auto_enabled": "reset_apply_live_auto_false",
    "kis_real_order_enabled": "reset_apply_kis_real_order_false",
    "kis_path_allowed": "reset_apply_kis_path_false",
    "order_intent_allowed": "reset_apply_order_intent_false",
    "paper_order_allowed": "reset_apply_paper_order_false",
    "oms_draft_allowed": "reset_apply_oms_draft_false",
}


def upgrade() -> None:
    op.create_table(
        "kis_reset_transition_applies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("apply_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("authorization_fingerprint", sa.String(64), nullable=False),
        sa.Column("close_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("close_fingerprint", sa.String(64), nullable=False),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("summary_id", sa.String(64), nullable=False),
        sa.Column("source_activation_transition_id", sa.String(64), nullable=False),
        sa.Column("current_activation_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("applied_transition_id", sa.String(64), nullable=True, index=True),
        sa.Column("applier_operator_name", sa.String(120), nullable=False),
        sa.Column("approver_names", sa.JSON(), nullable=False),
        sa.Column("authorization_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("observed_activation_state", sa.String(30), nullable=False),
        sa.Column("observed_output_mode", sa.String(30), nullable=False),
        sa.Column("resulting_activation_state", sa.String(30), nullable=True),
        sa.Column("resulting_output_mode", sa.String(30), nullable=True),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("authorization_still_authorized", sa.Boolean(), nullable=False),
        sa.Column("authorization_within_ttl", sa.Boolean(), nullable=False),
        sa.Column("close_still_closed", sa.Boolean(), nullable=False),
        sa.Column("source_state_ok", sa.Boolean(), nullable=False),
        sa.Column("head_is_confirm_rollback", sa.Boolean(), nullable=False),
        sa.Column("applier_is_approver", sa.Boolean(), nullable=False),
        sa.Column("transition_applied", sa.Boolean(), nullable=False),
        sa.Column("reset_applied", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('RESET_APPLIED', 'RESET_APPLY_BLOCKED')",
            name=f"{_APPLY}_reset_apply_status_valid",
        ),
        sa.CheckConstraint(
            "(transition_applied = true AND reset_applied = true "
            "AND status = 'RESET_APPLIED') OR "
            "(transition_applied = false AND reset_applied = false "
            "AND status = 'RESET_APPLY_BLOCKED')",
            name=f"{_APPLY}_reset_apply_status_consistent",
        ),
        sa.CheckConstraint(
            "(transition_applied = true AND applied_transition_id IS NOT NULL "
            "AND resulting_activation_state = 'DISABLED' "
            "AND resulting_output_mode = 'NONE') OR "
            "(transition_applied = false AND applied_transition_id IS NULL "
            "AND resulting_activation_state IS NULL AND resulting_output_mode IS NULL)",
            name=f"{_APPLY}_reset_apply_resulting_state_valid",
        ),
        sa.CheckConstraint(
            "network_calls = 0", name=f"{_APPLY}_reset_apply_network_calls_zero"
        ),
        *(
            sa.CheckConstraint(
                f"{name} = false", name=f"{_APPLY}_{_FALSE_CHECK_NAMES[name]}"
            )
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_reset_transition_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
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
        sa.UniqueConstraint("apply_id", "sequence_index", name="reset_lineage_seq_unique"),
        sa.UniqueConstraint("apply_id", "transition_id", name="reset_lineage_id_unique"),
    )

    op.create_table(
        "kis_reset_authorization_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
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
        sa.Column("action_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('APPROVE', 'REJECT', 'WITHDRAW')",
            name=f"{_AUTH}_reset_authorization_action_valid",
        ),
        sa.UniqueConstraint(
            "apply_id", "sequence_index", name="reset_authorization_seq_unique"
        ),
        sa.UniqueConstraint("apply_id", "action_id", name="reset_authorization_id_unique"),
    )

    op.create_table(
        "kis_reset_transition_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey("kis_reset_transition_applies.apply_id", ondelete="RESTRICT"),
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
            name=f"{_REVIEW}_reset_review_decision_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_reset_transition_reviews")
    op.drop_table("kis_reset_authorization_lineage")
    op.drop_table("kis_reset_transition_lineage")
    op.drop_table("kis_reset_transition_applies")
