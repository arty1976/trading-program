"""Create P8B live-gate design persistence and lifecycle tables.

Revision ID: 017_live_gate_design_review
Revises: 016_multirun_readiness_review
Create Date: 2026-07-02
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "017_live_gate_design_review"
down_revision: Union[str, None] = "016_multirun_readiness_review"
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
    table = "kis_virtual_live_gate_designs"
    op.create_table(
        table,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("design_id", sa.String(64), nullable=False),
        sa.Column("schema_version", sa.String(20), nullable=False),
        sa.Column("operator_package_id", sa.String(64), nullable=False),
        sa.Column("readiness_id", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("package_fingerprint", sa.String(64), nullable=False),
        sa.Column("design_policy_fingerprint", sa.String(64), nullable=False),
        sa.Column("risk_policy_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("oms_boundary_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("live_gate_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("reconciliation_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("operator_approval_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("kill_switch_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("audit_log_contract_fingerprint", sa.String(64), nullable=False),
        sa.Column("rollback_contract_fingerprint", sa.String(64), nullable=False),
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
            "status IN ('DESIGN_READY','NOT_READY','FAIL')",
            name=op.f("ck_kis_virtual_live_gate_designs_status_valid"),
        ),
        sa.CheckConstraint(
            "network_calls = 0",
            name=op.f("ck_kis_virtual_live_gate_designs_network_calls_zero"),
        ),
        *_false_checks(table),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_live_gate_designs")),
    )
    op.create_index(
        op.f("ix_kis_virtual_live_gate_designs_design_id"),
        table,
        ["design_id"],
        unique=True,
    )
    op.create_index(
        op.f("ix_kis_virtual_live_gate_designs_operator_package_id"),
        table,
        ["operator_package_id"],
    )
    op.create_index(
        op.f("ix_kis_virtual_live_gate_designs_readiness_id"),
        table,
        ["readiness_id"],
    )

    reviews = "kis_virtual_live_gate_design_reviews"
    op.create_table(
        reviews,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("review_id", sa.String(64), nullable=False),
        sa.Column("design_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name=op.f("ck_kis_virtual_live_gate_design_reviews_decision_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["design_id"],
            ["kis_virtual_live_gate_designs.design_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_live_gate_design_reviews_design_id_kis_virtual_live_gate_designs"
            ),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kis_virtual_live_gate_design_reviews")),
    )
    op.create_index(op.f(f"ix_{reviews}_review_id"), reviews, ["review_id"], unique=True)
    op.create_index(op.f(f"ix_{reviews}_design_id"), reviews, ["design_id"])

    revocations = "kis_virtual_live_gate_design_revocations"
    op.create_table(
        revocations,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("revocation_id", sa.String(64), nullable=False),
        sa.Column("design_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["design_id"],
            ["kis_virtual_live_gate_designs.design_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_live_gate_design_revocations_design_id_kis_virtual_live_gate_designs"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_live_gate_design_revocations")
        ),
    )
    op.create_index(
        op.f(f"ix_{revocations}_revocation_id"),
        revocations,
        ["revocation_id"],
        unique=True,
    )
    op.create_index(op.f(f"ix_{revocations}_design_id"), revocations, ["design_id"])

    supersessions = "kis_virtual_live_gate_design_supersessions"
    op.create_table(
        supersessions,
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("supersession_id", sa.String(64), nullable=False),
        sa.Column("old_design_id", sa.String(64), nullable=False),
        sa.Column("new_design_id", sa.String(64), nullable=False),
        sa.Column("operator_name", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "old_design_id != new_design_id",
            name=op.f("ck_kis_virtual_live_gate_design_supersessions_different_design"),
        ),
        sa.ForeignKeyConstraint(
            ["old_design_id"],
            ["kis_virtual_live_gate_designs.design_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_live_gate_design_supersessions_old_design_id_kis_virtual_live_gate_designs"
            ),
        ),
        sa.ForeignKeyConstraint(
            ["new_design_id"],
            ["kis_virtual_live_gate_designs.design_id"],
            ondelete="RESTRICT",
            name=op.f(
                "fk_kis_virtual_live_gate_design_supersessions_new_design_id_kis_virtual_live_gate_designs"
            ),
        ),
        sa.PrimaryKeyConstraint(
            "id", name=op.f("pk_kis_virtual_live_gate_design_supersessions")
        ),
        sa.UniqueConstraint("old_design_id", name="old_design_unique"),
    )
    op.create_index(
        op.f(f"ix_{supersessions}_supersession_id"),
        supersessions,
        ["supersession_id"],
        unique=True,
    )
    op.create_index(
        op.f(f"ix_{supersessions}_old_design_id"),
        supersessions,
        ["old_design_id"],
    )
    op.create_index(
        op.f(f"ix_{supersessions}_new_design_id"),
        supersessions,
        ["new_design_id"],
    )


def downgrade() -> None:
    op.drop_table("kis_virtual_live_gate_design_supersessions")
    op.drop_table("kis_virtual_live_gate_design_revocations")
    op.drop_table("kis_virtual_live_gate_design_reviews")
    op.drop_table("kis_virtual_live_gate_designs")
