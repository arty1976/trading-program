"""initial p1 tables

Revision ID: 001_initial_p1
Revises: 
Create Date: 2024-05-01 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '001_initial_p1'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'positions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('symbol', sa.String(length=10), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('avg_price', sa.Numeric(precision=15, scale=4), nullable=False),
        sa.Column('current_price', sa.Numeric(precision=15, scale=4), nullable=True),
        sa.Column('unrealized_pnl', sa.Numeric(precision=15, scale=4), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_updated', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_positions'),
        sa.UniqueConstraint('symbol', name='uq_positions_symbol')
    )
    op.create_index('ix_positions_symbol', 'positions', ['symbol'], unique=False)

    op.create_table(
        'orders',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('order_intent_id', sa.String(length=50), nullable=False),
        sa.Column('client_order_id', sa.String(length=100), nullable=False),
        sa.Column('symbol', sa.String(length=10), nullable=False),
        sa.Column('decision', sa.String(length=10), nullable=False),
        sa.Column('quantity', sa.Integer(), nullable=False),
        sa.Column('price', sa.Numeric(precision=15, scale=4), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('broker_order_id', sa.String(length=100), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_orders'),
        sa.UniqueConstraint('client_order_id', name='uq_orders_client_order_id')
    )
    op.create_index('ix_orders_order_intent_id', 'orders', ['order_intent_id'], unique=False)
    op.create_index('ix_orders_symbol', 'orders', ['symbol'], unique=False)

    op.create_table(
        'executions',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('execution_id', sa.String(length=100), nullable=False),
        sa.Column('client_order_id', sa.String(length=100), nullable=False),
        sa.Column('symbol', sa.String(length=10), nullable=False),
        sa.Column('executed_quantity', sa.Integer(), nullable=False),
        sa.Column('executed_price', sa.Numeric(precision=15, scale=4), nullable=False),
        sa.Column('executed_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_executions'),
        sa.UniqueConstraint('execution_id', name='uq_executions_execution_id')
    )
    op.create_index('ix_executions_client_order_id', 'executions', ['client_order_id'], unique=False)
    op.create_index('ix_executions_symbol', 'executions', ['symbol'], unique=False)

    op.create_table(
        'audit_logs',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=False),
        sa.Column('action', sa.String(length=50), nullable=False),
        sa.Column('entity_type', sa.String(length=50), nullable=False),
        sa.Column('entity_id', sa.String(length=100), nullable=False),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_audit_logs')
    )
    op.create_index('ix_audit_logs_timestamp', 'audit_logs', ['timestamp'], unique=False)
    op.create_index('ix_audit_logs_action', 'audit_logs', ['action'], unique=False)
    op.create_index('ix_audit_logs_entity_id', 'audit_logs', ['entity_id'], unique=False)

    op.create_table(
        'risk_events',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('timestamp', sa.DateTime(timezone=True), nullable=False),
        sa.Column('event_type', sa.String(length=50), nullable=False),
        sa.Column('severity', sa.String(length=20), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('symbol', sa.String(length=10), nullable=True),
        sa.Column('kill_switch_triggered', sa.Boolean(), nullable=True),
        sa.Column('details', sa.JSON(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint('id', name='pk_risk_events')
    )
    op.create_index('ix_risk_events_timestamp', 'risk_events', ['timestamp'], unique=False)
    op.create_index('ix_risk_events_event_type', 'risk_events', ['event_type'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_risk_events_event_type', table_name='risk_events')
    op.drop_index('ix_risk_events_timestamp', table_name='risk_events')
    op.drop_table('risk_events')

    op.drop_index('ix_audit_logs_entity_id', table_name='audit_logs')
    op.drop_index('ix_audit_logs_action', table_name='audit_logs')
    op.drop_index('ix_audit_logs_timestamp', table_name='audit_logs')
    op.drop_table('audit_logs')

    op.drop_index('ix_executions_symbol', table_name='executions')
    op.drop_index('ix_executions_client_order_id', table_name='executions')
    op.drop_table('executions')

    op.drop_index('ix_orders_symbol', table_name='orders')
    op.drop_index('ix_orders_order_intent_id', table_name='orders')
    op.drop_table('orders')

    op.drop_index('ix_positions_symbol', table_name='positions')
    op.drop_table('positions')
