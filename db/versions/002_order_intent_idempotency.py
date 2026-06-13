"""persist order intent idempotency

Revision ID: 002_order_intent_idempotency
Revises: 001_initial_p1
"""

from typing import Sequence, Union

from alembic import op

revision: str = "002_order_intent_idempotency"
down_revision: Union[str, None] = "001_initial_p1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.create_unique_constraint(
            "uq_orders_order_intent_id", ["order_intent_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch_op:
        batch_op.drop_constraint("uq_orders_order_intent_id", type_="unique")
