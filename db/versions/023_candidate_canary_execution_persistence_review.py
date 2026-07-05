"""Create P8S candidate canary execution persistence-review tables.

Revision ID: 023_candidate_canary_execution_persistence_review
Revises: 022_candidate_shadow_rollout_review
Create Date: 2026-07-05
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "023_candidate_canary_execution_persistence_review"
down_revision: Union[str, None] = "022_candidate_shadow_rollout_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_candidate_canary_executions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("execution_id", sa.String(120), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("source_plan_id", sa.String(120), nullable=False, index=True),
        sa.Column("source_plan_output_fingerprint", sa.String(64), nullable=True),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False, index=True),
        sa.Column("observation_day_count", sa.Integer(), nullable=False),
        sa.Column("breach_day_count", sa.Integer(), nullable=False),
        sa.Column("breach_day_ratio", sa.String(40), nullable=False),
        sa.Column("replay_parity_failure_count", sa.Integer(), nullable=False),
        sa.Column("mean_top_n_overlap_ratio", sa.String(40), nullable=False),
        sa.Column("worst_top_n_overlap_ratio", sa.String(40), nullable=False),
        sa.Column("mean_rank_delta", sa.String(40), nullable=False),
        sa.Column("worst_rank_delta", sa.String(40), nullable=False),
        sa.Column("mean_churn_ratio", sa.String(40), nullable=False),
        sa.Column("worst_churn_ratio", sa.String(40), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        sa.Column("virtual_execution_allowed", sa.Boolean(), nullable=False),
        sa.Column("order_submission_allowed", sa.Boolean(), nullable=False),
        sa.Column("hashkey_allowed", sa.Boolean(), nullable=False),
        sa.Column("signing_allowed", sa.Boolean(), nullable=False),
        sa.Column("cash_order_allowed", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_allowed", sa.Boolean(), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("signing_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("cash_order_endpoint_called", sa.Boolean(), nullable=False),
        sa.Column("oms_submit_attempted", sa.Boolean(), nullable=False),
        sa.Column("live_auto_enabled", sa.Boolean(), nullable=False),
        sa.Column("kis_real_order_enabled", sa.Boolean(), nullable=False),
        sa.Column("ranking_replacement_allowed", sa.Boolean(), nullable=False),
        sa.Column("target_weight_replacement_allowed", sa.Boolean(), nullable=False),
        sa.Column("order_intent_allowed", sa.Boolean(), nullable=False),
        sa.Column("paper_order_allowed", sa.Boolean(), nullable=False),
        sa.Column("oms_draft_allowed", sa.Boolean(), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('CANARY_OBSERVED', 'CANARY_BREACH_DETECTED', "
            "'EXECUTION_BLOCKED', 'NOT_READY', 'FAIL')",
            name="ck_kis_candidate_canary_executions_execution_status_valid",
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name="ck_kis_candidate_canary_executions_execution_network_calls_zero",
        ),
        sa.CheckConstraint("virtual_execution_allowed = false", name="ck_kis_candidate_canary_executions_virtual_execution_false"),
        sa.CheckConstraint("order_submission_allowed = false", name="ck_kis_candidate_canary_executions_order_submission_false"),
        sa.CheckConstraint("hashkey_allowed = false", name="ck_kis_candidate_canary_executions_hashkey_allowed_false"),
        sa.CheckConstraint("signing_allowed = false", name="ck_kis_candidate_canary_executions_signing_allowed_false"),
        sa.CheckConstraint("cash_order_allowed = false", name="ck_kis_candidate_canary_executions_cash_order_allowed_false"),
        sa.CheckConstraint("oms_submit_allowed = false", name="ck_kis_candidate_canary_executions_oms_submit_allowed_false"),
        sa.CheckConstraint("submitted = false", name="ck_kis_candidate_canary_executions_submitted_false"),
        sa.CheckConstraint("order_endpoint_called = false", name="ck_kis_candidate_canary_executions_order_endpoint_false"),
        sa.CheckConstraint("signing_endpoint_called = false", name="ck_kis_candidate_canary_executions_signing_endpoint_false"),
        sa.CheckConstraint("cash_order_endpoint_called = false", name="ck_kis_candidate_canary_executions_cash_order_endpoint_false"),
        sa.CheckConstraint("oms_submit_attempted = false", name="ck_kis_candidate_canary_executions_oms_submit_false"),
        sa.CheckConstraint("live_auto_enabled = false", name="ck_kis_candidate_canary_executions_live_auto_false"),
        sa.CheckConstraint("kis_real_order_enabled = false", name="ck_kis_candidate_canary_executions_kis_real_order_false"),
        sa.CheckConstraint("ranking_replacement_allowed = false", name="ck_kis_candidate_canary_executions_ranking_replacement_false"),
        sa.CheckConstraint("target_weight_replacement_allowed = false", name="ck_kis_candidate_canary_executions_target_weight_replacement_false"),
        sa.CheckConstraint("order_intent_allowed = false", name="ck_kis_candidate_canary_executions_order_intent_false"),
        sa.CheckConstraint("paper_order_allowed = false", name="ck_kis_candidate_canary_executions_paper_order_false"),
        sa.CheckConstraint("oms_draft_allowed = false", name="ck_kis_candidate_canary_executions_oms_draft_false"),
    )

    op.create_table(
        "kis_candidate_canary_execution_days",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "execution_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_canary_executions.execution_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("candidate_fingerprint", sa.String(64), nullable=False),
        sa.Column("legacy_output_fingerprint", sa.String(64), nullable=False),
        sa.Column("adopted_output_fingerprint", sa.String(64), nullable=True),
        sa.Column("top_n_overlap_ratio", sa.String(40), nullable=True),
        sa.Column("top_n_drift_ratio", sa.String(40), nullable=True),
        sa.Column("mean_rank_delta", sa.String(40), nullable=True),
        sa.Column("max_rank_delta", sa.String(40), nullable=True),
        sa.Column("sector_shift_count", sa.Integer(), nullable=True),
        sa.Column("daily_churn_ratio", sa.String(40), nullable=True),
        sa.Column("replay_parity_passed", sa.Boolean(), nullable=False),
        sa.Column("breach_detected", sa.Boolean(), nullable=False),
        sa.Column("breach_reason_codes", sa.JSON(), nullable=False),
        sa.Column("rollback_rule_results", sa.JSON(), nullable=False),
        sa.Column("observation_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "execution_id", "as_of_date", name="canary_execution_day_unique"
        ),
    )

    op.create_table(
        "kis_candidate_canary_execution_rollback_rules",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "execution_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_canary_executions.execution_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("rule_id", sa.String(80), nullable=False),
        sa.Column("metric", sa.String(80), nullable=False),
        sa.Column("evaluation_count", sa.Integer(), nullable=False),
        sa.Column("breach_count", sa.Integer(), nullable=False),
        sa.Column("breach_day_ratio", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "execution_id", "rule_id", name="canary_execution_rule_unique"
        ),
    )

    op.create_table(
        "kis_candidate_canary_execution_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "execution_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_canary_executions.execution_id",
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
            "decision IN ('APPROVED', 'REJECTED')",
            name="ck_kis_candidate_canary_execution_reviews_canary_execution_decision_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_candidate_canary_execution_reviews")
    op.drop_table("kis_candidate_canary_execution_rollback_rules")
    op.drop_table("kis_candidate_canary_execution_days")
    op.drop_table("kis_candidate_canary_executions")
