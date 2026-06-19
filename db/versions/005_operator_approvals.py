"""Create operator_approvals table

Revision ID: 005_operator_approvals
Revises: 004_p2_data_signals
Create Date: 2026-06-19 19:20:00.000000

"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "005_operator_approvals"
down_revision: Union[str, None] = "004_p2_data_signals"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "operator_approvals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("approval_id", sa.String(length=100), nullable=False),
        sa.Column("order_intent_id", sa.String(length=50), nullable=False),
        sa.Column("client_order_id", sa.String(length=100), nullable=True),
        sa.Column("symbol", sa.String(length=10), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("decision", sa.String(length=10), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("price", sa.Numeric(precision=15, scale=4), nullable=False),
        sa.Column("notional_value", sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("operator_name", sa.String(length=50), nullable=True),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operator_approvals")),
    )
    op.create_index("ix_operator_approvals_approval_id", "operator_approvals", ["approval_id"], unique=True)
    op.create_index("ix_operator_approvals_order_intent_id", "operator_approvals", ["order_intent_id"], unique=True)
    op.create_index("ix_operator_approvals_client_order_id", "operator_approvals", ["client_order_id"])
    op.create_index("ix_operator_approvals_symbol", "operator_approvals", ["symbol"])
    op.create_index("ix_operator_approvals_status", "operator_approvals", ["status"])
    op.create_index("ix_operator_approvals_valid_until", "operator_approvals", ["valid_until"])


def downgrade() -> None:
    op.drop_index("ix_operator_approvals_valid_until", table_name="operator_approvals")
    op.drop_index("ix_operator_approvals_status", table_name="operator_approvals")
    op.drop_index("ix_operator_approvals_symbol", table_name="operator_approvals")
    op.drop_index("ix_operator_approvals_client_order_id", table_name="operator_approvals")
    op.drop_index("ix_operator_approvals_order_intent_id", table_name="operator_approvals")
    op.drop_index("ix_operator_approvals_approval_id", table_name="operator_approvals")
    sa_bind = op.get_bind()
    # Check if table exists before dropping, for safety
    op.drop_table("operator_approvals")
