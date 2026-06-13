import pytest
from pathlib import Path
from backend.db.base import Base
from backend.db import models


def test_base_metadata_has_core_tables():
    """Verify that all core trading tables are registered in the Base metadata."""
    tables = Base.metadata.tables.keys()
    assert "market_daily_prices" in tables
    assert "listed_stock_history" in tables
    assert "stock_factors" in tables
    assert "stock_futures_daily" in tables
    assert "index_futures_daily" in tables
    assert "market_regime" in tables
    assert "ai_decisions" in tables
    assert "orders" in tables
    assert "executions" in tables
    assert "positions" in tables
    assert "portfolio_snapshots" in tables
    assert "risk_events" in tables
    assert "audit_logs" in tables
    assert "system_health" in tables


def test_migration_infrastructure_files_exist():
    """Verify that Alembic migration infrastructure files are present."""
    # Navigate from backend/tests/ to project root
    root_dir = Path(__file__).resolve().parents[2]
    assert (root_dir / "db" / "alembic.ini").exists(), "alembic.ini missing"
    assert (root_dir / "db" / "env.py").exists(), "env.py missing"
    assert (root_dir / "db" / "script.py.mako").exists(), "script.py.mako missing"
    assert (root_dir / "db" / "versions").is_dir(), "versions directory missing"
    assert (
        root_dir / "db" / "versions" / "002_order_intent_idempotency.py"
    ).exists(), "persistent idempotency migration missing"
