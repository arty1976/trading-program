"""Create reconciliation_checkpoints table.

Revision ID: 006_reconciliation_checkpoints
Revises: 005_operator_approvals
Create Date: 2026-06-19 21:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "006_reconciliation_checkpoints"
down_revision: Union[str, None] = "005_operator_approvals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "reconciliation_checkpoints",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("checkpoint_id", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("is_authoritative", sa.Boolean(), nullable=False),
        sa.Column("trading_mode", sa.String(length=20), nullable=False),
        sa.Column("broker_environment", sa.String(length=20), nullable=False),
        sa.Column("broker_name", sa.String(length=30), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mismatched_symbol_count", sa.Integer(), nullable=False),
        sa.Column("mismatched_order_count", sa.Integer(), nullable=False),
        sa.Column("reason_code", sa.String(length=50), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.CheckConstraint(
            "mismatched_order_count >= 0",
            name=op.f("ck_reconciliation_checkpoints_reconciliation_order_count_nonnegative"),
        ),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'CLEAN', 'MISMATCH', 'ERROR')",
            name=op.f("ck_reconciliation_checkpoints_reconciliation_status"),
        ),
        sa.CheckConstraint(
            "mismatched_symbol_count >= 0",
            name=op.f("ck_reconciliation_checkpoints_reconciliation_symbol_count_nonnegative"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reconciliation_checkpoints")),
    )
    op.create_index(
        "ix_reconciliation_checkpoints_authoritative_started_at",
        "reconciliation_checkpoints",
        ["is_authoritative", "started_at"],
        unique=False,
    )
    op.create_index(
        "ix_reconciliation_checkpoints_checkpoint_id",
        "reconciliation_checkpoints",
        ["checkpoint_id"],
        unique=True,
    )
    op.create_index(
        "ix_reconciliation_checkpoints_started_at",
        "reconciliation_checkpoints",
        ["started_at"],
        unique=False,
    )
    op.create_index(
        "ix_reconciliation_checkpoints_status",
        "reconciliation_checkpoints",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_reconciliation_checkpoints_valid_until",
        "reconciliation_checkpoints",
        ["valid_until"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_reconciliation_checkpoints_valid_until",
        table_name="reconciliation_checkpoints",
    )
    op.drop_index(
        "ix_reconciliation_checkpoints_status",
        table_name="reconciliation_checkpoints",
    )
    op.drop_index(
        "ix_reconciliation_checkpoints_started_at",
        table_name="reconciliation_checkpoints",
    )
    op.drop_index(
        "ix_reconciliation_checkpoints_checkpoint_id",
        table_name="reconciliation_checkpoints",
    )
    op.drop_index(
        "ix_reconciliation_checkpoints_authoritative_started_at",
        table_name="reconciliation_checkpoints",
    )
    op.drop_table("reconciliation_checkpoints")
