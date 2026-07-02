"""Create P8F pre-trade risk evaluation persistence and review tables.

Revision ID: 019_pretrade_risk_review
Revises: 018_risk_policy_review
Create Date: 2026-07-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "019_pretrade_risk_review"
down_revision: Union[str, None] = "018_risk_policy_review"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _false_checks(prefix: str) -> list[sa.CheckConstraint]:
    columns = (
        ("virtual_execution_allowed", "virtual_execution_false"),
        ("order_submission_allowed", "order_submission_false"),
        ("hashkey_allowed", "hashkey_allowed_false"),
        ("signing_allowed", "signing_allowed_false"),
        ("cash_order_allowed", "cash_order_allowed_false"),
        ("oms_submit_allowed", "oms_submit_allowed_false"),
        ("submitted", "submitted_false"),
        ("order_endpoint_called", "order_endpoint_false"),
        ("signing_endpoint_called", "signing_endpoint_false"),
        ("cash_order_endpoint_called", "cash_order_endpoint_false"),
        ("oms_submit_attempted", "oms_submit_false"),
        ("live_auto_enabled", "live_auto_false"),
        ("kis_real_order_enabled", "kis_real_order_false"),
    )
    return [
        sa.CheckConstraint(
            f"{column} = false", name=op.f(f"ck_{prefix}_{suffix}")
        )
        for column, suffix in columns
    ]


def upgrade() -> None:
    table = "kis_virtual_pretrade_risk_evaluations"
    op.create_table(
        table,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("evaluation_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("policy_id", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(120), nullable=False),
        sa.Column("policy_output_fingerprint", sa.String(64), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("batch_notional_krw", sa.String(40), nullable=False),
        sa.Column("candidate_count", sa.Integer(), nullable=False),
        sa.Column("context_fingerprint", sa.String(64), nullable=False),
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
            "status IN ('RISK_PASS','RISK_REJECT','FAIL')",
            name=op.f("ck_kis_virtual_pretrade_risk_evaluations_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_virtual_pretrade_risk_evaluations_network_calls_zero"),
        ),
        *_false_checks(table),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_pretrade_risk_evaluations")),
    )
    op.create_index(
        op.f("ix_kis_virtual_pretrade_risk_evaluations_evaluation_id"),
        table,
        ["evaluation_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_pretrade_risk_evaluations_policy_id"),
        table,
        ["policy_id"],
    )

    candidates = "kis_virtual_pretrade_risk_candidates"
    op.create_table(
        candidates,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("evaluation_id", sa.String(64), nullable=False),
        sa.Column("internal_order_id", sa.String(64), nullable=False),
        sa.Column("client_intent_ref", sa.String(120), nullable=False),
        sa.Column("symbol", sa.String(6), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("limit_price_krw", sa.String(40), nullable=False),
        sa.Column("notional_krw", sa.String(40), nullable=False),
        sa.Column("sector", sa.String(120), nullable=True),
        sa.Column("strategy_id", sa.String(120), nullable=True),
        sa.Column("draft_fingerprint", sa.String(64), nullable=False),
        sa.Column("submitted", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "side IN ('BUY','SELL')",
            name=op.f("ck_kis_virtual_pretrade_risk_candidates_side_valid"),
        ),
        sa.CheckConstraint(
            "submitted = false",
            name=op.f("ck_kis_virtual_pretrade_risk_candidates_candidate_submitted_false"),
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["kis_virtual_pretrade_risk_evaluations.evaluation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_pretrade_risk_candidates_evaluation_id_kis_virtual_pretrade_risk_evaluations"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_pretrade_risk_candidates")),
        sa.UniqueConstraint(
            "evaluation_id", "internal_order_id", name="candidate_unique"
        ),
    )
    op.create_index(
        op.f(f"ix_{candidates}_evaluation_id"), candidates, ["evaluation_id"]
    )

    checks = "kis_virtual_pretrade_risk_check_results"
    op.create_table(
        checks,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("evaluation_id", sa.String(64), nullable=False),
        sa.Column("check_name", sa.String(120), nullable=False),
        sa.Column("evaluated", sa.Boolean(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("missing_context", sa.Boolean(), nullable=False),
        sa.Column("reason_code", sa.String(120), nullable=False),
        sa.Column("detail", sa.String(300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["kis_virtual_pretrade_risk_evaluations.evaluation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_pretrade_risk_check_results_evaluation_id_kis_virtual_pretrade_risk_evaluations"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_pretrade_risk_check_results")
        ),
        sa.UniqueConstraint(
            "evaluation_id", "check_name", name="check_result_unique"
        ),
    )
    op.create_index(op.f(f"ix_{checks}_evaluation_id"), checks, ["evaluation_id"])

    reviews = "kis_virtual_pretrade_risk_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("evaluation_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_virtual_pretrade_risk_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["kis_virtual_pretrade_risk_evaluations.evaluation_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_pretrade_risk_reviews_evaluation_id_kis_virtual_pretrade_risk_evaluations"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_pretrade_risk_reviews")),
    )
    op.create_index(op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True)
    op.create_index(op.f(f"ix_{reviews}_evaluation_id"), reviews, ["evaluation_id"])


def downgrade() -> None:
    op.drop_table("kis_virtual_pretrade_risk_reviews")
    op.drop_table("kis_virtual_pretrade_risk_check_results")
    op.drop_table("kis_virtual_pretrade_risk_candidates")
    op.drop_table("kis_virtual_pretrade_risk_evaluations")
