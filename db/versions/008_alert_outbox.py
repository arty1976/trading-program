"""Create the durable operational alert outbox.

Revision ID: 008_alert_outbox
Revises: 007_safety_latches
Create Date: 2026-06-20 17:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "008_alert_outbox"
down_revision: Union[str, None] = "007_safety_latches"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "alert_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("alert_id", sa.String(length=100), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("event_type", sa.String(length=100), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("symbol", sa.String(length=20), nullable=True),
        sa.Column("trading_mode", sa.String(length=20), nullable=True),
        sa.Column("run_id", sa.String(length=100), nullable=True),
        sa.Column("strategy_id", sa.String(length=100), nullable=True),
        sa.Column("entity_type", sa.String(length=50), nullable=True),
        sa.Column("entity_id", sa.String(length=100), nullable=True),
        sa.Column("dedupe_key", sa.String(length=200), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "attempts >= 0",
            name=op.f("ck_alert_outbox_alert_outbox_attempts_nonnegative"),
        ),
        sa.CheckConstraint(
            "channel = 'TELEGRAM'",
            name=op.f("ck_alert_outbox_alert_outbox_channel_valid"),
        ),
        sa.CheckConstraint(
            "max_attempts > 0",
            name=op.f("ck_alert_outbox_alert_outbox_max_attempts_positive"),
        ),
        sa.CheckConstraint(
            "severity IN ('INFO', 'WARNING', 'CRITICAL')",
            name=op.f("ck_alert_outbox_alert_outbox_severity_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('PENDING', 'SENT', 'FAILED', 'SUPPRESSED')",
            name=op.f("ck_alert_outbox_alert_outbox_status_valid"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_alert_outbox")),
    )
    op.create_index("ix_alert_outbox_alert_id", "alert_outbox", ["alert_id"], unique=True)
    op.create_index("ix_alert_outbox_created_at", "alert_outbox", ["created_at"], unique=False)
    op.create_index("ix_alert_outbox_dedupe_key", "alert_outbox", ["dedupe_key"], unique=False)
    op.create_index("ix_alert_outbox_event_type", "alert_outbox", ["event_type"], unique=False)
    op.create_index("ix_alert_outbox_next_attempt_at", "alert_outbox", ["next_attempt_at"], unique=False)
    op.create_index("ix_alert_outbox_severity", "alert_outbox", ["severity"], unique=False)
    op.create_index("ix_alert_outbox_status", "alert_outbox", ["status"], unique=False)
    op.create_index("ix_alert_outbox_symbol", "alert_outbox", ["symbol"], unique=False)
    op.create_index("ix_alert_outbox_trading_mode", "alert_outbox", ["trading_mode"], unique=False)
    op.create_index(
        "ix_alert_outbox_status_next_attempt",
        "alert_outbox",
        ["status", "next_attempt_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_alert_outbox_status_next_attempt", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_trading_mode", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_symbol", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_status", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_severity", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_next_attempt_at", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_event_type", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_dedupe_key", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_created_at", table_name="alert_outbox")
    op.drop_index("ix_alert_outbox_alert_id", table_name="alert_outbox")
    op.drop_table("alert_outbox")
