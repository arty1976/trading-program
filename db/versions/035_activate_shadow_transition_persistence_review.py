"""Create P9T ACTIVATE_SHADOW transition persistence review tables.

Revision ID: 035_activate_shadow_transition_persistence_review
Revises: 034_shadow_activation_readiness_gate
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "035_activate_shadow_transition_persistence_review"
down_revision: Union[str, None] = "034_shadow_activation_readiness_gate"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_FALSE_FLAG_COLUMNS = (
    "arm_dry_run_applied",
    "rollout_started",
    "dual_write_capture_started",
    "capture_execution_started",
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

_FALSE_CHECK_NAMES = {
    "arm_dry_run_applied": "sate_arm_dry_run_applied_false",
    "rollout_started": "sate_rollout_started_false",
    "dual_write_capture_started": "sate_dual_write_capture_false",
    "capture_execution_started": "sate_capture_execution_false",
    "ranking_application_allowed": "sate_ranking_application_false",
    "ranking_replacement_allowed": "sate_ranking_replacement_false",
    "candidate_selection_replacement_allowed": "sate_candidate_selection_false",
    "adopted_ranking_authoritative": "sate_adopted_ranking_authoritative_false",
    "target_weight_replacement_allowed": "sate_target_weight_replacement_false",
    "order_intent_allowed": "sate_order_intent_false",
    "target_order_path_allowed": "sate_target_order_path_false",
    "oms_submit_allowed": "sate_oms_submit_allowed_false",
    "broker_order_allowed": "sate_broker_order_false",
    "kis_path_allowed": "sate_kis_path_false",
    "rollback_executed": "sate_rollback_executed_false",
    "rollback_execution_allowed": "sate_rollback_execution_false",
    "virtual_execution_allowed": "sate_virtual_execution_false",
    "order_submission_allowed": "sate_order_submission_false",
    "signing_allowed": "sate_signing_allowed_false",
    "cash_order_allowed": "sate_cash_order_allowed_false",
    "submitted": "sate_submitted_false",
    "order_endpoint_called": "sate_order_endpoint_false",
    "signing_endpoint_called": "sate_signing_endpoint_false",
    "cash_order_endpoint_called": "sate_cash_order_endpoint_false",
    "oms_submit_attempted": "sate_oms_submit_attempted_false",
    "live_auto_enabled": "sate_live_auto_enabled_false",
    "kis_real_order_enabled": "sate_kis_real_order_enabled_false",
    "paper_order_allowed": "sate_paper_order_false",
    "oms_draft_allowed": "sate_oms_draft_false",
}

_STATUS_CONSISTENT = (
    "(status = 'SHADOW_ACTIVATION_APPLIED' "
    "AND apply_operator_principal_id = designated_operator_principal_id "
    "AND transition_applied = true "
    "AND activate_shadow_applied = true "
    "AND shadow_activated = true "
    "AND shadow_active = true "
    "AND applied_transition_id IS NOT NULL "
    "AND applied_at IS NOT NULL "
    "AND initiate_action_id IS NOT NULL "
    "AND confirm_action_id IS NOT NULL "
    "AND governance_proof_fingerprint IS NOT NULL "
    "AND observed_pre_apply_state = 'DRY_RUN_ARMED' "
    "AND observed_pre_apply_output_mode = 'DRY_RUN' "
    "AND resulting_activation_state = 'SHADOW_ACTIVE' "
    "AND resulting_output_mode = 'DUAL_WRITE_SHADOW') OR "
    "(status = 'SHADOW_ACTIVATION_APPLY_BLOCKED' "
    "AND transition_applied = false "
    "AND activate_shadow_applied = false "
    "AND shadow_activated = false "
    "AND shadow_active = false "
    "AND applied_transition_id IS NULL "
    "AND applied_at IS NULL "
    "AND resulting_activation_state IS NULL "
    "AND resulting_output_mode IS NULL)"
)


def upgrade() -> None:
    op.create_table(
        "kis_shadow_activation_transition_applies",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("apply_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("governance_mode", sa.String(40), nullable=False),
        sa.Column("required_real_operator_count", sa.Integer(), nullable=False),
        sa.Column("required_authorization_action_count", sa.Integer(), nullable=False),
        sa.Column("co_operator_required", sa.Boolean(), nullable=False),
        sa.Column("authorization_id", sa.String(64), nullable=False, index=True),
        sa.Column("authorization_fingerprint", sa.String(64), nullable=False),
        sa.Column("initiate_action_id", sa.String(64), nullable=True),
        sa.Column("initiate_action_fingerprint", sa.String(64), nullable=True),
        sa.Column("confirm_action_id", sa.String(64), nullable=True),
        sa.Column("confirm_action_fingerprint", sa.String(64), nullable=True),
        sa.Column(
            "designated_operator_principal_id",
            sa.String(120),
            nullable=False,
            index=True,
        ),
        sa.Column("apply_operator_principal_id", sa.String(120), nullable=False),
        sa.Column("apply_operator_display_name", sa.String(120), nullable=True),
        sa.Column("readiness_id", sa.String(64), nullable=False, index=True),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("source_arm_dry_run_transition_id", sa.String(64), nullable=True),
        sa.Column("source_reset_transition_id", sa.String(64), nullable=True),
        sa.Column("applied_transition_id", sa.String(64), nullable=True, index=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("governance_proof_fingerprint", sa.String(64), nullable=True),
        sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("earliest_confirm_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cooldown_satisfied", sa.Boolean(), nullable=False),
        sa.Column("authorization_within_ttl", sa.Boolean(), nullable=False),
        sa.Column(
            "authorization_journal_replay_verified", sa.Boolean(), nullable=False
        ),
        sa.Column("same_principal_verified", sa.Boolean(), nullable=False),
        sa.Column("authorization_still_authorized", sa.Boolean(), nullable=False),
        sa.Column("readiness_verified", sa.Boolean(), nullable=False),
        sa.Column("activation_binding_verified", sa.Boolean(), nullable=False),
        sa.Column("source_state_ok", sa.Boolean(), nullable=False),
        sa.Column("head_is_arm_dry_run", sa.Boolean(), nullable=False),
        sa.Column("previous_is_reset", sa.Boolean(), nullable=False),
        sa.Column("source_gate_verified", sa.Boolean(), nullable=False),
        sa.Column("observed_pre_apply_state", sa.String(30), nullable=False),
        sa.Column("observed_pre_apply_output_mode", sa.String(30), nullable=False),
        sa.Column("observed_pre_apply_head", sa.String(64), nullable=True),
        sa.Column("resulting_activation_state", sa.String(30), nullable=True),
        sa.Column("resulting_output_mode", sa.String(30), nullable=True),
        sa.Column("proposed_action", sa.String(30), nullable=False),
        sa.Column("proposed_from_state", sa.String(30), nullable=False),
        sa.Column("proposed_to_state", sa.String(30), nullable=False),
        sa.Column("transition_applied", sa.Boolean(), nullable=False),
        sa.Column("activate_shadow_applied", sa.Boolean(), nullable=False),
        sa.Column("shadow_activated", sa.Boolean(), nullable=False),
        sa.Column("shadow_active", sa.Boolean(), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("source_gate_json", sa.JSON(), nullable=True),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *[
            sa.Column(name, sa.Boolean(), nullable=False)
            for name in _FALSE_FLAG_COLUMNS
        ],
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('SHADOW_ACTIVATION_APPLIED', 'SHADOW_ACTIVATION_APPLY_BLOCKED')",
            name="sate_status_valid",
        ),
        sa.CheckConstraint("apply_id LIKE 'SATE-%'", name="sate_apply_id_prefix"),
        sa.CheckConstraint(
            "authorization_id LIKE 'SHAE-%'", name="sate_authorization_id_prefix"
        ),
        sa.CheckConstraint(
            "readiness_id LIKE 'SARE-%'", name="sate_readiness_id_prefix"
        ),
        sa.CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="sate_governance_mode"
        ),
        sa.CheckConstraint(
            "required_real_operator_count = 1", name="sate_one_real_operator"
        ),
        sa.CheckConstraint(
            "required_authorization_action_count = 2", name="sate_two_confirmations"
        ),
        sa.CheckConstraint("co_operator_required = false", name="sate_no_co_operator"),
        sa.CheckConstraint(_STATUS_CONSISTENT, name="sate_status_consistent"),
        sa.CheckConstraint("network_calls = 0", name="sate_network_calls_zero"),
        *[
            sa.CheckConstraint(f"{name} = false", name=_FALSE_CHECK_NAMES[name])
            for name in _FALSE_FLAG_COLUMNS
        ],
    )

    op.create_table(
        "kis_shadow_activation_transition_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_transition_applies.apply_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("transition_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("previous_transition_id", sa.String(64), nullable=True),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("from_state", sa.String(30), nullable=False),
        sa.Column("to_state", sa.String(30), nullable=False),
        sa.Column("output_mode", sa.String(30), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("governance_mode", sa.String(40), nullable=True),
        sa.Column("governance_authorization_id", sa.String(64), nullable=True),
        sa.Column("governance_authorization_fingerprint", sa.String(64), nullable=True),
        sa.Column("acting_operator_principal_id", sa.String(120), nullable=True),
        sa.Column("initiate_action_id", sa.String(64), nullable=True),
        sa.Column("confirm_action_id", sa.String(64), nullable=True),
        sa.Column("governance_proof_fingerprint", sa.String(64), nullable=True),
        sa.Column("has_co_operator", sa.Boolean(), nullable=False),
        sa.Column("transition_fingerprint", sa.String(64), nullable=False),
        sa.Column("transition_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "apply_id", "sequence_index", name="sate_lineage_seq_unique"
        ),
        sa.UniqueConstraint("apply_id", "transition_id", name="sate_lineage_id_unique"),
    )

    op.create_table(
        "kis_shadow_activation_authorization_lineage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_transition_applies.apply_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sequence_index", sa.Integer(), nullable=False),
        sa.Column("action_id", sa.String(64), nullable=False),
        sa.Column("previous_action_id", sa.String(64), nullable=True),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("operator_principal_id", sa.String(120), nullable=False),
        sa.Column("operator_display_name", sa.String(120), nullable=True),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("observed_activation_head", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=True),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("designated_operator_principal_id", sa.String(120), nullable=False),
        sa.Column("minimum_confirmation_delay_seconds", sa.Integer(), nullable=False),
        sa.Column("authorization_ttl_seconds", sa.Integer(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("action_fingerprint", sa.String(64), nullable=False),
        sa.Column("action_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('INITIATE', 'CONFIRM', 'REJECT', 'WITHDRAW')",
            name="sate_authorization_action_valid",
        ),
        sa.UniqueConstraint("apply_id", "sequence_index", name="sate_auth_seq_unique"),
        sa.UniqueConstraint("apply_id", "action_id", name="sate_auth_id_unique"),
    )

    op.create_table(
        "kis_shadow_activation_governance_proofs",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_transition_applies.apply_id",
                ondelete="RESTRICT",
            ),
            unique=True,
            nullable=False,
            index=True,
        ),
        sa.Column("governance_mode", sa.String(40), nullable=False),
        sa.Column("authorization_id", sa.String(64), nullable=False),
        sa.Column("authorization_fingerprint", sa.String(64), nullable=False),
        sa.Column("designated_operator_principal_id", sa.String(120), nullable=False),
        sa.Column("initiate_action_id", sa.String(64), nullable=False),
        sa.Column("initiate_action_fingerprint", sa.String(64), nullable=False),
        sa.Column("confirm_action_id", sa.String(64), nullable=False),
        sa.Column("confirm_action_fingerprint", sa.String(64), nullable=False),
        sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("earliest_confirm_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False),
        sa.Column("readiness_fingerprint", sa.String(64), nullable=False),
        sa.Column("observed_activation_head", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("source_gate_id", sa.String(64), nullable=False),
        sa.Column("source_gate_fingerprint", sa.String(64), nullable=False),
        sa.Column("policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("proof_fingerprint", sa.String(64), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "governance_mode = 'SINGLE_OPERATOR_TWO_STEP'", name="satp_governance_mode"
        ),
        sa.CheckConstraint(
            "initiate_action_id <> confirm_action_id", name="satp_actions_distinct"
        ),
        sa.CheckConstraint(
            "initiate_action_fingerprint <> confirm_action_fingerprint",
            name="satp_action_fingerprints_distinct",
        ),
        sa.CheckConstraint("initiated_at < confirmed_at", name="satp_initiate_precedes"),
    )

    op.create_table(
        "kis_shadow_activation_transition_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "apply_id",
            sa.String(64),
            sa.ForeignKey(
                "kis_shadow_activation_transition_applies.apply_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("reviewer_principal_id", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('ACK', 'DISPUTE')", name="satr_review_decision_valid"
        ),
        sa.CheckConstraint("review_id LIKE 'SATR-%'", name="satr_review_id_prefix"),
    )


def downgrade() -> None:
    op.drop_table("kis_shadow_activation_transition_reviews")
    op.drop_table("kis_shadow_activation_governance_proofs")
    op.drop_table("kis_shadow_activation_authorization_lineage")
    op.drop_table("kis_shadow_activation_transition_lineage")
    op.drop_table("kis_shadow_activation_transition_applies")
