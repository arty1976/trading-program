"""Create append-only database restore markers.

Revision ID: 009_database_restore_events
Revises: 008_alert_outbox
Create Date: 2026-06-22 19:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "009_database_restore_events"
down_revision: Union[str, None] = "008_alert_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "database_restore_events",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("restore_id", sa.String(length=100), nullable=False),
        sa.Column("evidence_id", sa.String(length=100), nullable=False),
        sa.Column("database_backend", sa.String(length=20), nullable=False),
        sa.Column("backup_sha256", sa.String(length=64), nullable=False),
        sa.Column("restored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by", sa.String(length=100), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "database_backend IN ('sqlite', 'postgresql')",
            name=op.f("ck_database_restore_events_database_restore_events_backend_valid"),
        ),
        sa.CheckConstraint(
            "length(backup_sha256) = 64",
            name=op.f("ck_database_restore_events_database_restore_events_sha256_length"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_database_restore_events")),
    )
    op.create_index(
        "ix_database_restore_events_evidence_id",
        "database_restore_events",
        ["evidence_id"],
        unique=False,
    )
    op.create_index(
        "ix_database_restore_events_restore_id",
        "database_restore_events",
        ["restore_id"],
        unique=True,
    )
    op.create_index(
        "ix_database_restore_events_restored_at",
        "database_restore_events",
        ["restored_at"],
        unique=False,
    )
    op.create_index(
        "ix_database_restore_events_restored_at_id",
        "database_restore_events",
        ["restored_at", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_database_restore_events_restored_at_id",
        table_name="database_restore_events",
    )
    op.drop_index(
        "ix_database_restore_events_restored_at",
        table_name="database_restore_events",
    )
    op.drop_index(
        "ix_database_restore_events_restore_id",
        table_name="database_restore_events",
    )
    op.drop_index(
        "ix_database_restore_events_evidence_id",
        table_name="database_restore_events",
    )
    op.drop_table("database_restore_events")
