"""Create P8D versioned risk-policy persistence and lifecycle tables.

Revision ID: 018_risk_policy_review
Revises: 017_live_gate_design_review
Create Date: 2026-07-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "018_risk_policy_review"
down_revision: Union[str, None] = "017_live_gate_design_review"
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
    table = "kis_virtual_risk_policies"
    op.create_table(
        table,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("policy_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("policy_version", sa.String(120), nullable=True),
        sa.Column("design_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("design_status", sa.String(32), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("effective_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("max_order_notional_krw", sa.String(40), nullable=True),
        sa.Column("max_batch_notional_krw", sa.String(40), nullable=True),
        sa.Column("max_daily_notional_krw", sa.String(40), nullable=True),
        sa.Column("max_symbol_exposure_pct", sa.String(40), nullable=True),
        sa.Column("max_sector_exposure_pct", sa.String(40), nullable=True),
        sa.Column("max_loss_limit_krw", sa.String(40), nullable=True),
        sa.Column("max_open_orders", sa.Integer(), nullable=True),
        sa.Column("min_cash_buffer_krw", sa.String(40), nullable=True),
        sa.Column("max_price_deviation_bps", sa.String(40), nullable=True),
        sa.Column("max_stale_quote_seconds", sa.Integer(), nullable=True),
        sa.Column("allowed_market_sessions_json", sa.JSON(), nullable=False),
        sa.Column("policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("source_fingerprint", sa.String(64), nullable=False),
        sa.Column("design_output_fingerprint", sa.String(64), nullable=False),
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
            "status IN ('RISK_POLICY_READY','NOT_READY','FAIL')",
            name=op.f("ck_kis_virtual_risk_policies_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_virtual_risk_policies_network_calls_zero"),
        ),
        *_false_checks(table),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_risk_policies")),
    )
    op.create_index(
        op.f("ix_kis_virtual_risk_policies_policy_id"),
        table,
        ["policy_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_risk_policies_policy_version"),
        table,
        ["policy_version"],
    )
    op.create_index(
        op.f("ix_kis_virtual_risk_policies_design_id"),
        table,
        ["design_id"],
    )

    checks = "kis_virtual_risk_policy_checks"
    op.create_table(
        checks,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("policy_id", sa.String(64), nullable=False),
        sa.Column("check_name", sa.String(120), nullable=False),
        sa.Column("required", sa.Boolean(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("check_fingerprint", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["kis_virtual_risk_policies.policy_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_risk_policy_checks_policy_id_kis_virtual_risk_policies"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_risk_policy_checks")),
        sa.UniqueConstraint("policy_id", "check_name", name="policy_check_unique"),
    )
    op.create_index(op.f(f"ix_{checks}_policy_id"), checks, ["policy_id"])

    reviews = "kis_virtual_risk_policy_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("policy_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_virtual_risk_policy_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["kis_virtual_risk_policies.policy_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_risk_policy_reviews_policy_id_kis_virtual_risk_policies"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_risk_policy_reviews")),
    )
    op.create_index(op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True)
    op.create_index(op.f(f"ix_{reviews}_policy_id"), reviews, ["policy_id"])

    revocations = "kis_virtual_risk_policy_revocations"
    op.create_table(
        revocations,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("revocation_id", sa.String(64), nullable=False),
        sa.Column("policy_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["policy_id"],
            ["kis_virtual_risk_policies.policy_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_risk_policy_revocations_policy_id_kis_virtual_risk_policies"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_risk_policy_revocations")
        ),
    )
    op.create_index(
        op.f(f"ix_{revocations}_revocation_id"),
        revocations,
        ["revocation_id"],
        unique=True,
    )
    op.create_index(op.f(f"ix_{revocations}_policy_id"), revocations, ["policy_id"])

    supersessions = "kis_virtual_risk_policy_supersessions"
    op.create_table(
        supersessions,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("supersession_id", sa.String(64), nullable=False),
        sa.Column("old_policy_id", sa.String(64), nullable=False),
        sa.Column("new_policy_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "old_policy_id != new_policy_id",
            name=op.f("ck_kis_virtual_risk_policy_supersessions_different_policy"),
        ),
        sa.ForeignKeyConstraint(
            ["old_policy_id"],
            ["kis_virtual_risk_policies.policy_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_risk_policy_supersessions_old_policy_id_kis_virtual_risk_policies"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["new_policy_id"],
            ["kis_virtual_risk_policies.policy_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_risk_policy_supersessions_new_policy_id_kis_virtual_risk_policies"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_risk_policy_supersessions")
        ),
        sa.UniqueConstraint("old_policy_id", name="old_policy_unique"),
    )
    op.create_index(
        op.f(f"ix_{supersessions}_supersession_id"),
        supersessions,
        ["supersession_id"],
        unique=True,
    )
    op.create_index(
        op.f(f"ix_{supersessions}_old_policy_id"),
        supersessions,
        ["old_policy_id"],
    )
    op.create_index(
        op.f(f"ix_{supersessions}_new_policy_id"),
        supersessions,
        ["new_policy_id"],
    )


def downgrade() -> None:
    op.drop_table("kis_virtual_risk_policy_supersessions")
    op.drop_table("kis_virtual_risk_policy_revocations")
    op.drop_table("kis_virtual_risk_policy_reviews")
    op.drop_table("kis_virtual_risk_policy_checks")
    op.drop_table("kis_virtual_risk_policies")
