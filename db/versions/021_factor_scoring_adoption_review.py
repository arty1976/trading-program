"""Create P8L factor comparison adoption-review tables.

Revision ID: 021_factor_scoring_adoption_review
Revises: 020_backtest_walkforward_review
Create Date: 2026-07-03
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "021_factor_scoring_adoption_review"
down_revision: Union[str, None] = "020_backtest_walkforward_review"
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
    comparisons = "kis_factor_comparisons"
    op.create_table(
        comparisons,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("comparison_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("config_fingerprint", sa.String(64), nullable=False),
        sa.Column("baseline_policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("improved_policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("dataset_config_fingerprint", sa.String(64), nullable=False),
        sa.Column("output_fingerprint", sa.String(64), nullable=False),
        sa.Column("seed_count", sa.Integer(), nullable=False),
        sa.Column("improved_seed_count", sa.Integer(), nullable=False),
        sa.Column("improved_seed_ratio", sa.String(40), nullable=False),
        sa.Column("mean_oos_sharpe_delta", sa.String(40), nullable=False),
        sa.Column("mean_rank_ic_delta", sa.String(40), nullable=False),
        sa.Column("improved_policy_json", sa.JSON(), nullable=False),
        sa.Column("evidence_json", sa.JSON(), nullable=False),
        sa.Column("network_calls", sa.Integer(), nullable=False),
        *_false_columns(),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('IMPROVED','NOT_IMPROVED','FAIL')",
            name=op.f("ck_kis_factor_comparisons_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_factor_comparisons_network_calls_zero"),
        ),
        *_false_checks(comparisons),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_factor_comparisons")),
    )
    op.create_index(
        op.f(f"ix_{comparisons}_comparison_id"),
        comparisons,
        ["comparison_id"],
        unique=True,
    )
    op.create_index(
        op.f(f"ix_{comparisons}_config_fingerprint"),
        comparisons,
        ["config_fingerprint"],
    )

    seeds = "kis_factor_comparison_seed_results"
    op.create_table(
        seeds,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("comparison_id", sa.String(64), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("dataset_fingerprint", sa.String(64), nullable=False),
        sa.Column("baseline_walkforward_id", sa.String(64), nullable=False),
        sa.Column("improved_walkforward_id", sa.String(64), nullable=False),
        sa.Column("oos_sharpe_delta", sa.String(40), nullable=False),
        sa.Column("rank_ic_delta", sa.String(40), nullable=False),
        sa.Column("baseline_oos_positive_ratio", sa.String(40), nullable=False),
        sa.Column("improved_oos_positive_ratio", sa.String(40), nullable=False),
        sa.Column("baseline_fragile_axis_count", sa.Integer(), nullable=False),
        sa.Column("improved_fragile_axis_count", sa.Integer(), nullable=False),
        sa.Column("improved", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["kis_factor_comparisons.comparison_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_factor_comparison_seed_results_comparison_id_kis_factor_comparisons"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_factor_comparison_seed_results")
        ),
        sa.UniqueConstraint("comparison_id", "seed", name="comparison_seed_unique"),
    )
    op.create_index(op.f(f"ix_{seeds}_comparison_id"), seeds, ["comparison_id"])

    factor_ic = "kis_factor_comparison_factor_ic"
    op.create_table(
        factor_ic,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("comparison_id", sa.String(64), nullable=False),
        sa.Column("factor_name", sa.String(60), nullable=False),
        sa.Column("mean_rank_ic", sa.String(40), nullable=False),
        sa.Column("baseline_weight", sa.String(40), nullable=False),
        sa.Column("improved_weight", sa.String(40), nullable=False),
        sa.Column("valid_days", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["kis_factor_comparisons.comparison_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_factor_comparison_factor_ic_comparison_id_kis_factor_comparisons"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_factor_comparison_factor_ic")
        ),
        sa.UniqueConstraint(
            "comparison_id", "factor_name", name="comparison_factor_unique"
        ),
    )
    op.create_index(
        op.f(f"ix_{factor_ic}_comparison_id"), factor_ic, ["comparison_id"]
    )

    reviews = "kis_factor_comparison_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("comparison_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_factor_comparison_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["kis_factor_comparisons.comparison_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_factor_comparison_reviews_comparison_id_kis_factor_comparisons"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_factor_comparison_reviews")
        ),
    )
    op.create_index(op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True)
    op.create_index(op.f(f"ix_{reviews}_comparison_id"), reviews, ["comparison_id"])

    adoptions = "kis_factor_scoring_adoptions"
    op.create_table(
        adoptions,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("comparison_id", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(120), nullable=False),
        sa.Column("policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("policy_json", sa.JSON(), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("adopted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["comparison_id"],
            ["kis_factor_comparisons.comparison_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_factor_scoring_adoptions_comparison_id_kis_factor_comparisons"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_factor_scoring_adoptions")),
    )
    op.create_index(
        op.f(f"ix_{adoptions}_adoption_id"), adoptions, ["adoption_id"], unique=True
    )
    op.create_index(
        op.f(f"ix_{adoptions}_comparison_id"), adoptions, ["comparison_id"]
    )

    revocations = "kis_factor_scoring_adoption_revocations"
    op.create_table(
        revocations,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("revocation_id", sa.String(64), nullable=False),
        sa.Column("adoption_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["adoption_id"],
            ["kis_factor_scoring_adoptions.adoption_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_factor_scoring_adoption_revocations_adoption_id_kis_factor_scoring_adoptions"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_factor_scoring_adoption_revocations")
        ),
    )
    op.create_index(
        op.f(f"ix_{revocations}_revocation_id"),
        revocations,
        ["revocation_id"],
        unique=True,
    )
    op.create_index(
        op.f(f"ix_{revocations}_adoption_id"), revocations, ["adoption_id"]
    )


def downgrade() -> None:
    op.drop_table("kis_factor_scoring_adoption_revocations")
    op.drop_table("kis_factor_scoring_adoptions")
    op.drop_table("kis_factor_comparison_reviews")
    op.drop_table("kis_factor_comparison_factor_ic")
    op.drop_table("kis_factor_comparison_seed_results")
    op.drop_table("kis_factor_comparisons")
