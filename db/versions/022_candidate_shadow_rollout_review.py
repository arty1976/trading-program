"""Create P8O candidate shadow persistence and rollout review tables.

Revision ID: 022_candidate_shadow_rollout_review
Revises: 021_factor_scoring_adoption_review
Create Date: 2026-07-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "022_candidate_shadow_rollout_review"
down_revision: Union[str, None] = "021_factor_scoring_adoption_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _false_columns() -> list[sa.Column]:
    return [
        sa.Column(name, sa.Boolean(), nullable=False)
        for name in (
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
        )
    ]


def _false_checks(table: str) -> list[sa.CheckConstraint]:
    suffixes = {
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
    }
    return [
        sa.CheckConstraint(
            f"{column} = false", name=op.f(f"ck_{table}_{suffix}")
        )
        for column, suffix in suffixes.items()
    ]


def upgrade() -> None:
    validations = "kis_candidate_shadow_validations"
    op.create_table(
        validations,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("shadow_validation_id", sa.String(120), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=True),
        sa.Column("policy_fingerprint", sa.String(64), nullable=True),
        sa.Column("candidate_evidence_id", sa.String(120), nullable=True),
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
        *_false_columns(),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('SHADOW_VALIDATED','LEGACY_USED','NOT_READY','FAIL')",
            name=op.f("ck_kis_candidate_shadow_validations_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_candidate_shadow_validations_network_calls_zero"),
        ),
        *_false_checks(validations),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_candidate_shadow_validations")
        ),
    )
    op.create_index(
        op.f(f"ix_{validations}_shadow_validation_id"),
        validations,
        ["shadow_validation_id"],
        unique=True,
    )

    rows = "kis_candidate_shadow_rows"
    op.create_table(
        rows,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("shadow_validation_id", sa.String(120), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("sector", sa.String(80), nullable=True),
        sa.Column("legacy_score", sa.String(40), nullable=False),
        sa.Column("adopted_score", sa.String(40), nullable=True),
        sa.Column("score_delta", sa.String(40), nullable=True),
        sa.Column("legacy_rank", sa.Integer(), nullable=False),
        sa.Column("adopted_rank", sa.Integer(), nullable=True),
        sa.Column("rank_delta", sa.Integer(), nullable=True),
        sa.Column("legacy_in_top_n", sa.Boolean(), nullable=False),
        sa.Column("adopted_in_top_n", sa.Boolean(), nullable=False),
        sa.Column("movement", sa.String(32), nullable=False),
        sa.Column("row_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "movement IN ('PROMOTED','DEMOTED','UNCHANGED','NEW_TOP_N',"
            "'DROPPED_FROM_TOP_N','UNKNOWN')",
            name=op.f("ck_kis_candidate_shadow_rows_movement_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["shadow_validation_id"],
            ["kis_candidate_shadow_validations.shadow_validation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_candidate_shadow_rows_shadow_validation_id_kis_candidate_shadow_validations"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_candidate_shadow_rows")),
        sa.UniqueConstraint(
            "shadow_validation_id", "symbol", name="shadow_validation_symbol_unique"
        ),
    )
    op.create_index(
        op.f(f"ix_{rows}_shadow_validation_id"), rows, ["shadow_validation_id"]
    )

    shifts = "kis_candidate_shadow_sector_shifts"
    op.create_table(
        shifts,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("shadow_validation_id", sa.String(120), nullable=False),
        sa.Column("sector", sa.String(80), nullable=False),
        sa.Column("legacy_top_n_count", sa.Integer(), nullable=False),
        sa.Column("adopted_top_n_count", sa.Integer(), nullable=False),
        sa.Column("count_delta", sa.Integer(), nullable=False),
        sa.Column("shift_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["shadow_validation_id"],
            ["kis_candidate_shadow_validations.shadow_validation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_candidate_shadow_sector_shifts_shadow_validation_id_kis_candidate_shadow_validations"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_candidate_shadow_sector_shifts")
        ),
        sa.UniqueConstraint(
            "shadow_validation_id", "sector", name="shadow_validation_sector_unique"
        ),
    )
    op.create_index(
        op.f(f"ix_{shifts}_shadow_validation_id"),
        shifts,
        ["shadow_validation_id"],
    )

    reviews = "kis_candidate_shadow_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("shadow_validation_id", sa.String(120), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_candidate_shadow_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["shadow_validation_id"],
            ["kis_candidate_shadow_validations.shadow_validation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_candidate_shadow_reviews_shadow_validation_id_kis_candidate_shadow_validations"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_candidate_shadow_reviews")
        ),
    )
    op.create_index(
        op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True
    )
    op.create_index(
        op.f(f"ix_{reviews}_shadow_validation_id"),
        reviews,
        ["shadow_validation_id"],
    )


def downgrade() -> None:
    op.drop_table("kis_candidate_shadow_reviews")
    op.drop_table("kis_candidate_shadow_sector_shifts")
    op.drop_table("kis_candidate_shadow_rows")
    op.drop_table("kis_candidate_shadow_validations")
