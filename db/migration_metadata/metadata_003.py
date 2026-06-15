import sqlalchemy as sa

target_metadata = sa.MetaData()

LEGACY_TABLE_NAMES = (
    "positions",
    "orders",
    "executions",
    "audit_logs",
    "risk_events",
)

BASELINE_TABLE_NAMES = (
    "market_daily_prices",
    "listed_stock_history",
    "stock_factors",
    "stock_futures_daily",
    "index_futures_daily",
    "market_regime",
    "portfolio_snapshots",
    "ai_decisions",
    "system_health",
)

TARGET_TABLE_NAMES = LEGACY_TABLE_NAMES + BASELINE_TABLE_NAMES

# 1. positions
sa.Table(
    "positions",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("avg_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("current_price", sa.Numeric(15, 4), nullable=True),
    sa.Column("unrealized_pnl", sa.Numeric(15, 4), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("last_updated", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_positions_symbol", "symbol", unique=True),
)

# 2. orders
sa.Table(
    "orders",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("order_intent_id", sa.String(50), nullable=False),
    sa.Column("client_order_id", sa.String(100), nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("decision", sa.String(10), nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("price", sa.Numeric(15, 4), nullable=False),
    sa.Column("status", sa.String(20), nullable=False),
    sa.Column("broker_order_id", sa.String(100), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("client_order_id", name="uq_orders_client_order_id"),
    sa.Index("ix_orders_order_intent_id", "order_intent_id", unique=True),
    sa.Index("ix_orders_symbol", "symbol", unique=False),
)

# 3. executions
sa.Table(
    "executions",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("execution_id", sa.String(100), nullable=False),
    sa.Column("client_order_id", sa.String(100), nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("executed_quantity", sa.Integer, nullable=False),
    sa.Column("executed_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("execution_id", name="uq_executions_execution_id"),
    sa.Index("ix_executions_client_order_id", "client_order_id", unique=False),
    sa.Index("ix_executions_symbol", "symbol", unique=False),
)

# 4. audit_logs
sa.Table(
    "audit_logs",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    sa.Column("action", sa.String(50), nullable=False),
    sa.Column("entity_type", sa.String(50), nullable=False),
    sa.Column("entity_id", sa.String(100), nullable=False),
    sa.Column("details", sa.JSON, nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_audit_logs_timestamp", "timestamp", unique=False),
    sa.Index("ix_audit_logs_action", "action", unique=False),
    sa.Index("ix_audit_logs_entity_id", "entity_id", unique=False),
)

# 5. risk_events
sa.Table(
    "risk_events",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    sa.Column("event_type", sa.String(50), nullable=False),
    sa.Column("severity", sa.String(20), nullable=False),
    sa.Column("description", sa.Text, nullable=True),
    sa.Column("symbol", sa.String(10), nullable=True),
    sa.Column("kill_switch_triggered", sa.Boolean, nullable=True),
    sa.Column("details", sa.JSON, nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_risk_events_timestamp", "timestamp", unique=False),
    sa.Index("ix_risk_events_event_type", "event_type", unique=False),
)

# 6. market_daily_prices
sa.Table(
    "market_daily_prices",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("trade_date", sa.Date, nullable=False),
    sa.Column("open_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("high_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("low_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("close_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("volume", sa.Integer, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_market_daily_prices_symbol", "symbol", unique=False),
    sa.Index("ix_market_daily_prices_trade_date", "trade_date", unique=False),
)

# 7. listed_stock_history
sa.Table(
    "listed_stock_history",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("company_name", sa.String(100), nullable=False),
    sa.Column("market_type", sa.String(20), nullable=False),
    sa.Column("listing_date", sa.Date, nullable=False),
    sa.Column("delisting_date", sa.Date, nullable=True),
    sa.Column("is_suspended", sa.Boolean, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_listed_stock_history_symbol", "symbol", unique=False),
)

# 8. stock_factors
sa.Table(
    "stock_factors",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("calc_date", sa.Date, nullable=False),
    sa.Column("momentum_score", sa.Numeric(10, 4), nullable=True),
    sa.Column("value_score", sa.Numeric(10, 4), nullable=True),
    sa.Column("quality_score", sa.Numeric(10, 4), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_stock_factors_symbol", "symbol", unique=False),
    sa.Index("ix_stock_factors_calc_date", "calc_date", unique=False),
)

# 9. stock_futures_daily
sa.Table(
    "stock_futures_daily",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("trade_date", sa.Date, nullable=False),
    sa.Column("close_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("open_interest", sa.Integer, nullable=False),
    sa.Column("volume", sa.Integer, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_stock_futures_daily_symbol", "symbol", unique=False),
    sa.Index("ix_stock_futures_daily_trade_date", "trade_date", unique=False),
)

# 10. index_futures_daily
sa.Table(
    "index_futures_daily",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("trade_date", sa.Date, nullable=False),
    sa.Column("close_price", sa.Numeric(15, 4), nullable=False),
    sa.Column("open_interest", sa.Integer, nullable=False),
    sa.Column("volume", sa.Integer, nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_index_futures_daily_symbol", "symbol", unique=False),
    sa.Index("ix_index_futures_daily_trade_date", "trade_date", unique=False),
)

# 11. market_regime
sa.Table(
    "market_regime",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("regime_date", sa.Date, nullable=False),
    sa.Column("state", sa.String(20), nullable=False),
    sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_market_regime_regime_date", "regime_date", unique=False),
)

# 12. portfolio_snapshots
sa.Table(
    "portfolio_snapshots",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("snapshot_date", sa.DateTime(timezone=True), nullable=False),
    sa.Column("total_asset", sa.Numeric(20, 4), nullable=False),
    sa.Column("cash_balance", sa.Numeric(20, 4), nullable=False),
    sa.Column("stock_value", sa.Numeric(20, 4), nullable=False),
    sa.Column("cash_ratio", sa.Numeric(5, 4), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.Index("ix_portfolio_snapshots_snapshot_date", "snapshot_date", unique=False),
)

# 13. ai_decisions
sa.Table(
    "ai_decisions",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("decision_id", sa.String(50), nullable=False),
    sa.Column("symbol", sa.String(10), nullable=False),
    sa.Column("decision_type", sa.String(20), nullable=False),
    sa.Column("raw_response", sa.JSON, nullable=False),
    sa.Column("validator_status", sa.String(20), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    sa.UniqueConstraint("decision_id", name="uq_ai_decisions_decision_id"),
    sa.Index("ix_ai_decisions_symbol", "symbol", unique=False),
)

# 14. system_health
sa.Table(
    "system_health",
    target_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True, nullable=False),
    sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
    sa.Column("process_status", sa.String(20), nullable=False),
    sa.Column("db_status", sa.String(20), nullable=False),
    sa.Column("api_status", sa.String(20), nullable=False),
    sa.Column("details", sa.JSON, nullable=True),
)


legacy_metadata = sa.MetaData()
for _table_name in LEGACY_TABLE_NAMES:
    target_metadata.tables[_table_name].to_metadata(legacy_metadata)
