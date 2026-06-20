"""Create and seed durable runtime safety latches.

Revision ID: 007_safety_latches
Revises: 006_reconciliation_checkpoints
Create Date: 2026-06-20 10:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from datetime import datetime
from zoneinfo import ZoneInfo


revision: str = "007_safety_latches"
down_revision: Union[str, None] = "006_reconciliation_checkpoints"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "safety_latches",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("latch_type", sa.String(length=30), nullable=False),
        sa.Column("state", sa.String(length=20), nullable=False),
        sa.Column("tripped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tripped_by", sa.String(length=100), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("reset_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reset_by", sa.String(length=100), nullable=True),
        sa.Column("reset_reason", sa.Text(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "latch_type IN ('kill_switch', 'emergency_stop')",
            name=op.f("ck_safety_latches_safety_latches_type_valid"),
        ),
        sa.CheckConstraint(
            "state IN ('NORMAL', 'TRIPPED')",
            name=op.f("ck_safety_latches_safety_latches_state_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_safety_latches")),
        sa.UniqueConstraint("latch_type", name=op.f("uq_safety_latches_latch_type")),
    )
    op.create_index(
        "ix_safety_latches_latch_type",
        "safety_latches",
        ["latch_type"],
        unique=False,
    )
    now = datetime.now(ZoneInfo("Asia/Seoul"))
    table = sa.table(
        "safety_latches",
        sa.column("latch_type", sa.String(length=30)),
        sa.column("state", sa.String(length=20)),
        sa.column("version", sa.Integer()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        table,
        [
            {
                "latch_type": "kill_switch",
                "state": "NORMAL",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            },
            {
                "latch_type": "emergency_stop",
                "state": "NORMAL",
                "version": 1,
                "created_at": now,
                "updated_at": now,
            },
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_safety_latches_latch_type", table_name="safety_latches")
    op.drop_table("safety_latches")
