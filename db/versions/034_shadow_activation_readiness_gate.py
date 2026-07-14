"""Create P9Q shadow activation readiness gate tables.

Revision ID: 034_shadow_activation_readiness_gate
Revises: 033_new_rollout_start_authorization_persistence_review
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "034_shadow_activation_readiness_gate"
down_revision: Union[str, None] = "033_new_rollout_start_authorization_persistence_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_READINESS = "ck_kis_shadow_activation_readiness"
_LINEAGE = "ck_kis_shadow_activation_readiness_lineage"

_FALSE_FLAG_COLUMNS = (
    "transition_applied",
    "arm_dry_run_applied",
    "activate_shadow_applied",
    "shadow_activated",
    "shadow_activation_authorized",
    "rollout_started",
    "dual_write_started",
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
        "kis_shadow_activation_readiness",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("readiness_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("readiness_status", sa.String(60), nullable=False),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("arm_dry_run_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("arm_dry_run_apply_fingerprint", sa.String(64), nullable=False),
        sa.Column("arm_dry_run_close_status", sa.String(60), nullable=False),
        sa.Column(
            "new_rollout_start_authorization_id",
            sa.String(64),
            nullable=False,
            index=True,
        ),
        sa.Column("authorization_fingerprint", sa.String(64), nullable=False),
        sa.Column("new_rollout_readiness_id", sa.String(64), nullable=False, index=True),
        sa.Column("new_rollout_readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("reset_apply_id", sa.String(64), nullable=False, index=True),
        sa.Column("reset_authorization_id", sa.String(64), nullable=False),
        sa.Column("rollback_close_id", sa.String(64), nullable=False),
        sa.Column("confirm_authorization_id", sa.String(64), nullable=False),
        sa.Column("confirm_candidate_id", sa.String(64), nullable=False),
        sa.Column("rollback_apply_id", sa.String(64), nullable=False),
        sa.Column("request_authorization_id", sa.String(64), nullable=False),
        sa.Column("monitoring_candidate_id", sa.String(64), nullable=False),
        sa.Column("summary_id", sa.String(64), nullable=False, index=True),
        sa.Column("confirm_transition_id", sa.String(64), nullable=False),
        sa.Column("reset_transition_id", sa.String(64), nullable=False),
        sa.Column("arm_dry_run_transition_id", sa.String(64), nullable=True, index=True),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("observed_activation_state", sa.String(30), nullable=False),
        sa.Column("observed_output_mode", sa.String(30), nullable=False),
        sa.Column("observed_activation_head", sa.String(64), nullable=True),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("proposed_from_state", sa.String(30), nullable=False),
        sa.Column("proposed_to_state", sa.String(30), nullable=False),
        sa.Column("proposed_output_mode", sa.String(30), nullable=False),
        sa.Column("dual_operator_required", sa.Boolean(), nullable=False),
        sa.Column("required_transition_operators", sa.Integer(), nullable=False),
        sa.Column("arm_dry_run_transition_closed", sa.Boolean(), nullable=False),
        sa.Column("arm_dry_run_replay_verified", sa.Boolean(), nullable=False),
        sa.Column("authorization_audit_verified", sa.Boolean(), nullable=False),
        sa.Column("authorization_valid_at_apply", sa.Boolean(), nullable=False),
        sa.Column("authorization_currently_expired", sa.Boolean(), nullable=False),
        sa.Column("authorization_expired_after_apply", sa.Boolean(), nullable=False),
        sa.Column("authorization_revoked_before_apply", sa.Boolean(), nullable=False),
        sa.Column("authorization_revoked_after_apply", sa.Boolean(), nullable=False),
        sa.Column("historical_readiness_verified", sa.Boolean(), nullable=False),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("source_gate_verified", sa.Boolean(), nullable=False),
        sa.Column("lineage_verified", sa.Boolean(), nullable=False),
        sa.Column("shadow_activation_ready_candidate", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *(sa.Column(name, sa.Boolean(), nullable=False) for name in _FALSE_FLAG_COLUMNS),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("readiness_id LIKE 'SARE-%'", name=f"{_READINESS}_id_prefix"),
        sa.CheckConstraint(
            "arm_dry_run_apply_id LIKE 'ADTE-%'", name=f"{_READINESS}_adte_prefix"
        ),
        sa.CheckConstraint(
            "new_rollout_start_authorization_id LIKE 'NSAE-%'",
            name=f"{_READINESS}_nsae_prefix",
        ),
        sa.CheckConstraint(
            "new_rollout_readiness_id LIKE 'NRRE-%'",
            name=f"{_READINESS}_nrre_prefix",
        ),
        sa.CheckConstraint(
            "reset_apply_id LIKE 'RSTE-%'", name=f"{_READINESS}_rste_prefix"
        ),
        sa.CheckConstraint(
            "reset_authorization_id LIKE 'RSAE-%'",
            name=f"{_READINESS}_rsae_prefix",
        ),
        sa.CheckConstraint(
            "rollback_close_id LIKE 'CTAE-%'", name=f"{_READINESS}_ctae_prefix"
        ),
        sa.CheckConstraint(
            "confirm_transition_id LIKE 'CRAT-%'",
            name=f"{_READINESS}_confirm_crat_prefix",
        ),
        sa.CheckConstraint(
            "reset_transition_id LIKE 'CRAT-%'",
            name=f"{_READINESS}_reset_crat_prefix",
        ),
        sa.CheckConstraint(
            "arm_dry_run_transition_id IS NULL OR arm_dry_run_transition_id LIKE 'CRAT-%'",
            name=f"{_READINESS}_arm_crat_prefix",
        ),
        sa.CheckConstraint("adoption_id LIKE 'FSA-%'", name=f"{_READINESS}_fsa_prefix"),
        sa.CheckConstraint(
            "source_gate_id IS NULL OR source_gate_id LIKE 'CRRG-%'",
            name=f"{_READINESS}_crrg_prefix",
        ),
        sa.CheckConstraint(
            "readiness_status IN ('SHADOW_ACTIVATION_READY_CANDIDATE', "
            "'SHADOW_ACTIVATION_READINESS_BLOCKED', "
            "'SHADOW_ACTIVATION_READINESS_DISPUTED')",
            name=f"{_READINESS}_status_valid",
        ),
        sa.CheckConstraint(
            "proposed_action = 'ACTIVATE_SHADOW' "
            "AND proposed_from_state = 'DRY_RUN_ARMED' "
            "AND proposed_to_state = 'SHADOW_ACTIVE' "
            "AND proposed_output_mode = 'DUAL_WRITE_SHADOW'",
            name=f"{_READINESS}_proposed_transition_canonical",
        ),
        sa.CheckConstraint(
            "dual_operator_required = true AND required_transition_operators = 2",
            name=f"{_READINESS}_dual_operator_required",
        ),
        sa.CheckConstraint(
            "readiness_status <> 'SHADOW_ACTIVATION_READY_CANDIDATE' OR "
            "(shadow_activation_ready_candidate = true "
            "AND observed_activation_state = 'DRY_RUN_ARMED' "
            "AND observed_output_mode = 'DRY_RUN' "
            "AND observed_activation_head = arm_dry_run_transition_id "
            "AND arm_dry_run_transition_id IS NOT NULL "
            "AND arm_dry_run_close_status = 'ARM_DRY_RUN_TRANSITION_CLOSED' "
            "AND arm_dry_run_transition_closed = true "
            "AND arm_dry_run_replay_verified = true "
            "AND authorization_audit_verified = true "
            "AND authorization_valid_at_apply = true "
            "AND authorization_revoked_before_apply = false "
            "AND authorization_revoked_after_apply = false "
            "AND historical_readiness_verified = true "
            "AND activation_binding_verified = true "
            "AND source_gate_verified = true "
            "AND lineage_verified = true)",
            name=f"{_READINESS}_ready_candidate_consistent",
        ),
        sa.CheckConstraint(
            "readiness_status = 'SHADOW_ACTIVATION_READY_CANDIDATE' OR "
            "shadow_activation_ready_candidate = false",
            name=f"{_READINESS}_non_ready_not_candidate",
        ),
        sa.CheckConstraint("network_calls = 0", name=f"{_READINESS}_network_zero"),
        *(
            sa.CheckConstraint(f"{name} = false", name=f"{_READINESS}_{name}_false")
            for name in _FALSE_FLAG_COLUMNS
        ),
    )

    op.create_table(
        "kis_shadow_activation_readiness_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_readiness.readiness_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("lineage_type", sa.String(50), nullable=False),
        sa.Column("lineage_id", sa.String(64), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=True),
        sa.Column("previous_lineage_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "lineage_type IN ('P9O_ARM_DRY_RUN_CLOSE', 'P9N_ARM_DRY_RUN_APPLY', "
            "'P9P_START_AUTHORIZATION_AUDIT', 'P9M_START_AUTHORIZATION', "
            "'P9L_NEW_ROLLOUT_READINESS', 'P9J_RESET_CLOSE', 'P9I_RESET_APPLY', "
            "'P9K_RESET_AUTHORIZATION', 'P9E_ROLLBACK_CLOSE', "
            "'P9C_CONFIRM_AUTHORIZATION', 'P9B_CONFIRM_CANDIDATE', "
            "'P9A_ROLLBACK_APPLY', 'P8Z_REQUEST_AUTHORIZATION', "
            "'P8Y_MONITORING_CANDIDATE', 'P8X_MONITORING_SUMMARY', "
            "'P8U_CONFIRM_TRANSITION', 'P8U_RESET_TRANSITION', "
            "'P8U_ARM_DRY_RUN_TRANSITION', 'P8T_PROMOTION_GATE', "
            "'P8S_ADOPTION', 'P8R_SOURCE_GATE')",
            name=f"{_LINEAGE}_type_valid",
        ),
        sa.UniqueConstraint("readiness_id", "sequence_index", name="sare_lineage_seq_unique"),
        sa.UniqueConstraint("readiness_id", "lineage_type", name="sare_lineage_type_unique"),
    )

    op.create_table(
        "kis_shadow_activation_readiness_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "readiness_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_readiness.readiness_id",
                ondelete="RESTRICT",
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
            "decision IN ('ACK', 'DISPUTE')", name="sare_review_decision_valid"
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_shadow_activation_readiness_reviews")
    op.drop_table("kis_shadow_activation_readiness_lineage")
    op.drop_table("kis_shadow_activation_readiness")
