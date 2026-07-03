"""Create P8O candidate shadow rollout-review tables.

Revision ID: 022_candidate_shadow_rollout_review
Revises: 021_factor_scoring_adoption_review
Create Date: 2026-07-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "022_candidate_shadow_rollout_review"
down_revision: Union[str, None] = "021_factor_scoring_adoption_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "kis_candidate_shadow_validations",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("shadow_validation_id", sa.String(120), unique=True, nullable=False, index=True),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("changed_symbol_count", sa.Integer(), nullable=True),
        sa.Column("top_n", sa.Integer(), nullable=False),
        sa.Column("top_n_overlap_count", sa.Integer(), nullable=True),
        sa.Column("top_n_overlap_ratio", sa.String(40), nullable=True),
        sa.Column("max_abs_score_delta", sa.String(40), nullable=True),
        sa.Column("max_abs_rank_delta", sa.Integer(), nullable=True),
        sa.Column("mean_abs_score_delta", sa.String(40), nullable=True),
        sa.Column("mean_abs_rank_delta", sa.String(40), nullable=True),
        sa.Column("sector_shift_count", sa.Integer(), nullable=True),
        sa.Column("input_fingerprint", sa.String(64), nullable=False),
        sa.Column("legacy_output_fingerprint", sa.String(64), nullable=False),
        sa.Column("adopted_output_fingerprint", sa.String(64), nullable=True),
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
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('SHADOW_VALIDATED', 'LEGACY_USED', 'NOT_READY', 'FAIL')",
            name="ck_kis_candidate_shadow_validations_status_valid",
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name="ck_kis_candidate_shadow_validations_network_calls_zero",
        ),
        sa.CheckConstraint("virtual_execution_allowed = false", name="ck_kis_candidate_shadow_validations_virtual_execution_false"),
        sa.CheckConstraint("order_submission_allowed = false", name="ck_kis_candidate_shadow_validations_order_submission_false"),
        sa.CheckConstraint("hashkey_allowed = false", name="ck_kis_candidate_shadow_validations_hashkey_allowed_false"),
        sa.CheckConstraint("signing_allowed = false", name="ck_kis_candidate_shadow_validations_signing_allowed_false"),
        sa.CheckConstraint("cash_order_allowed = false", name="ck_kis_candidate_shadow_validations_cash_order_allowed_false"),
        sa.CheckConstraint("oms_submit_allowed = false", name="ck_kis_candidate_shadow_validations_oms_submit_allowed_false"),
        sa.CheckConstraint("submitted = false", name="ck_kis_candidate_shadow_validations_submitted_false"),
        sa.CheckConstraint("order_endpoint_called = false", name="ck_kis_candidate_shadow_validations_order_endpoint_false"),
        sa.CheckConstraint("signing_endpoint_called = false", name="ck_kis_candidate_shadow_validations_signing_endpoint_false"),
        sa.CheckConstraint("cash_order_endpoint_called = false", name="ck_kis_candidate_shadow_validations_cash_order_endpoint_false"),
        sa.CheckConstraint("oms_submit_attempted = false", name="ck_kis_candidate_shadow_validations_oms_submit_false"),
        sa.CheckConstraint("live_auto_enabled = false", name="ck_kis_candidate_shadow_validations_live_auto_false"),
        sa.CheckConstraint("kis_real_order_enabled = false", name="ck_kis_candidate_shadow_validations_kis_real_order_false"),
    )

    op.create_table(
        "kis_candidate_shadow_rows",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "shadow_validation_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_shadow_validations.shadow_validation_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("sector", sa.String(60), nullable=True),
        sa.Column("legacy_score", sa.String(40), nullable=False),
        sa.Column("adopted_score", sa.String(40), nullable=True),
        sa.Column("score_delta", sa.String(40), nullable=True),
        sa.Column("legacy_rank", sa.Integer(), nullable=False),
        sa.Column("adopted_rank", sa.Integer(), nullable=True),
        sa.Column("rank_delta", sa.Integer(), nullable=True),
        sa.Column("legacy_in_top_n", sa.Boolean(), nullable=False),
        sa.Column("adopted_in_top_n", sa.Boolean(), nullable=False),
        sa.Column("movement", sa.String(30), nullable=False),
        sa.Column("row_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "shadow_validation_id", "symbol", name="shadow_row_unique"
        ),
    )

    op.create_table(
        "kis_candidate_shadow_sector_shifts",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "shadow_validation_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_shadow_validations.shadow_validation_id",
                ondelete="RESTRICT",
            ),
            nullable=False,
            index=True,
        ),
        sa.Column("sector", sa.String(60), nullable=False),
        sa.Column("legacy_top_n_count", sa.Integer(), nullable=False),
        sa.Column("adopted_top_n_count", sa.Integer(), nullable=False),
        sa.Column("count_delta", sa.Integer(), nullable=False),
        sa.Column("shift_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "shadow_validation_id", "sector", name="shadow_sector_unique"
        ),
    )

    op.create_table(
        "kis_candidate_shadow_reviews",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("review_id", sa.String(64), unique=True, nullable=False, index=True),
        sa.Column(
            "shadow_validation_id",
            sa.String(120),
            sa.ForeignKey(
                "kis_candidate_shadow_validations.shadow_validation_id",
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
            name="ck_kis_candidate_shadow_reviews_decision_valid",
        ),
    )


def downgrade() -> None:
    op.drop_table("kis_candidate_shadow_reviews")
    op.drop_table("kis_candidate_shadow_sector_shifts")
    op.drop_table("kis_candidate_shadow_rows")
    op.drop_table("kis_candidate_shadow_validations")
