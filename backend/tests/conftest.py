import os
import sys

# Ensure DATABASE_URL is set before any backend modules are imported to prevent
# module-level engine creation from failing or using unintended defaults.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/quant_trading")
os.environ["TESTING"] = "1"

# Add project root to sys.path if needed
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
