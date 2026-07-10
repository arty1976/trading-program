"""Create P9L new-rollout-cycle readiness gate tables.

Revision ID: 031_new_rollout_cycle_readiness_gate
Revises: 030_reset_authorization_persistence_review
Create Date: 2026-07-10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "031_new_rollout_cycle_readiness_gate"
down_revision: Union[str, None] = "030_reset_authorization_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_READINESS = "ck_kis_new_rollout_cycle_readiness"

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


def upgrade() -> None:
    op.create_table(
        "kis_new_rollout_cycle_readiness",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("readiness_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("readiness_status", sa.String(40), nullable=False),
        sa.Column("reset_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("rollback_close_id", sa.String(64), nullable=False, index=True),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False, index=True),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_transition_id", sa.String(64), nullable=True),
        sa.Column("confirm_transition_id", sa.String(64), nullable=False),
        sa.Column("source_transition_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("observed_activation_state", sa.String(30), nullable=False),
        sa.Column("observed_output_mode", sa.String(30), nullable=False),
        sa.Column("reset_cycle_status", sa.String(40), nullable=False),
        sa.Column("rollback_chain_close_status", sa.String(40), nullable=False),
        sa.Column("authorization_snapshot_verified", sa.Boolean(), nullable=False),
        sa.Column("authorization_valid_at_apply", sa.Boolean(), nullable=False),
        sa.Column("authorization_currently_expired", sa.Boolean(), nullable=False),
        sa.Column("authorization_revoked_after_evidence", sa.Boolean(), nullable=False),
        sa.Column("revoking_action_id", sa.String(64), nullable=True),
        sa.Column("revoking_action_type", sa.String(20), nullable=True),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("reset_replay_verified", sa.Boolean(), nullable=False),
        sa.Column("rollback_close_replay_verified", sa.Boolean(), nullable=False),
        sa.Column("new_rollout_ready_candidate", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "readiness_status IN ('NEW_ROLLOUT_READY_CANDIDATE', "
            "'NEW_ROLLOUT_READINESS_BLOCKED', 'NEW_ROLLOUT_READINESS_DISPUTED')",
            name=f"{_READINESS}_status_valid",
        ),
        sa.CheckConstraint(
            "readiness_id LIKE 'NRRE-%'", name=f"{_READINESS}_readiness_id_prefix"
        ),
        sa.CheckConstraint(
            "reset_apply_id LIKE 'RSTE-%'", name=f"{_READINESS}_reset_apply_id_prefix"
        ),
        sa.CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'",
            name=f"{_READINESS}_reset_authorization_id_prefix",
        ),
        sa.CheckConstraint(
            "rollback_close_id LIKE 'CTAE-%'",
            name=f"{_READINESS}_rollback_close_id_prefix",
        ),
        sa.CheckConstraint(
            "confirm_transition_id LIKE 'CRAT-%'",
            name=f"{_READINESS}_confirm_transition_id_prefix",
        ),
        sa.CheckConstraint(
            "reset_transition_id IS NULL OR reset_transition_id LIKE 'CRAT-%'",
            name=f"{_READINESS}_reset_transition_id_prefix",
        ),
        sa.CheckConstraint(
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
            name=f"{_READINESS}_ready_candidate_consistent",
        ),
        sa.CheckConstraint(
            "readiness_status = 'NEW_ROLLOUT_READY_CANDIDATE' OR "
            "new_rollout_ready_candidate = false",
            name=f"{_READINESS}_non_ready_not_candidate",
        ),
        sa.CheckConstraint("network_calls = 0", name=f"{_READINESS}_network_zero"),
        *(
            sa.CheckConstraint(f"{name} = false", name=f"new_rollout_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_new_rollout_cycle_readiness_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_new_rollout_cycle_readiness.readiness_id", ondelete="RESTRICT"
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("lineage_type", sa.String(40), nullable=False),
        sa.Column("lineage_id", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=True),
        sa.Column("previous_lineage_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "lineage_type IN ('P9J_RESET_CLOSE', 'P9I_RESET_APPLY', "
            "'P9K_RESET_AUTHORIZATION', 'P9E_ROLLBACK_CLOSE', "
            "'P9C_CONFIRM_AUTHORIZATION', 'P9B_CONFIRM_CANDIDATE', "
            "'P9A_ROLLBACK_APPLY', 'P8Z_REQUEST_AUTHORIZATION', "
            "'P8Y_MONITORING_CANDIDATE', 'P8X_MONITORING_SUMMARY', "
            "'P8U_RESET_TRANSITION', 'P8U_CONFIRM_TRANSITION')",
            name="ck_kis_new_rollout_lineage_type_valid",
        ),
        sa.UniqueConstraint(
            "readiness_id", "sequence_index", name="new_rollout_lineage_seq_unique"
        ),
        sa.UniqueConstraint(
            "readiness_id", "lineage_type", name="new_rollout_lineage_type_unique"
        ),
    )

    op.create_table(
        "kis_new_rollout_cycle_readiness_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_new_rollout_cycle_readiness.readiness_id", ondelete="RESTRICT"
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
            name="ck_kis_new_rollout_review_decision_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_new_rollout_cycle_readiness_reviews")
    op.drop_table("kis_new_rollout_cycle_readiness_lineage")
    op.drop_table("kis_new_rollout_cycle_readiness")
