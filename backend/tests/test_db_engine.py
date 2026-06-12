import pytest
import os
import sys
from unittest.mock import patch, MagicMock
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.pool import StaticPool, NullPool, QueuePool
from sqlalchemy import text

from backend.db.engine import get_database_url, create_db_engine, get_session


class TestGetDatabaseUrl:
    def test_from_settings(self):
        mock_settings = MagicMock()
        mock_settings.DATABASE_URL = "postgresql+asyncpg://user:pass@localhost/db"
        mock_config = MagicMock()
        mock_config.get_settings.return_value = mock_settings
        
        with patch.dict(sys.modules, {"backend.config": mock_config}):
            assert get_database_url() == "postgresql+asyncpg://user:pass@localhost/db"

    def test_from_env_when_settings_fails(self):
        mock_config = MagicMock()
        mock_config.get_settings.side_effect = Exception("No settings")
        
        with patch.dict(sys.modules, {"backend.config": mock_config}):
            with patch.dict(os.environ, {"DATABASE_URL": "sqlite+aiosqlite:///env.db"}):
                assert get_database_url() == "sqlite+aiosqlite:///env.db"

    def test_default_when_all_fail(self):
        mock_config = MagicMock()
        mock_config.get_settings.side_effect = Exception("No settings")
        
        with patch.dict(sys.modules, {"backend.config": mock_config}):
            env_copy = os.environ.copy()
            if "DATABASE_URL" in env_copy:
                del env_copy["DATABASE_URL"]
            with patch.dict(os.environ, env_copy, clear=True):
                assert get_database_url() == "sqlite+aiosqlite:///./local.db"


class TestCreateDbEngine:
    def test_sqlite_engine_uses_nullpool(self):
        with patch("backend.db.engine.get_database_url", return_value="sqlite+aiosqlite:///./test.db"):
            eng = create_db_engine()
            assert isinstance(eng.pool, NullPool)
            eng.dispose()

    def test_postgres_engine_uses_queuepool(self):
        with patch("backend.db.engine.get_database_url", return_value="postgresql+asyncpg://user:pass@localhost/db"):
            with patch.dict(os.environ, {"DB_POOL_SIZE": "5", "DB_MAX_OVERFLOW": "10", "DB_POOL_TIMEOUT": "30"}):
                eng = create_db_engine()
                assert isinstance(eng.pool, QueuePool)
                assert eng.pool.size() == 5
                assert eng.pool._max_overflow == 10
                eng.dispose()

    def test_invalid_url_raises(self):
        with patch("backend.db.engine.get_database_url", return_value="dummy://invalid"):
            with pytest.raises(Exception):
                create_db_engine()


class TestGetSession:
    @pytest.mark.asyncio
    async def test_successful_commit(self):
        engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        
        with patch("backend.db.engine.async_session_factory", factory):
            async with get_session() as session:
                assert isinstance(session, AsyncSession)
                result = await session.execute(text("SELECT 1"))
                assert result.scalar() == 1
                
        await engine.dispose()

    @pytest.mark.asyncio
    async def test_rollback_on_exception(self):
        engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
        
        with patch("backend.db.engine.async_session_factory", factory):
            with pytest.raises(ValueError, match="Test error"):
                async with get_session() as session:
                    raise ValueError("Test error")
                    
        await engine.dispose()
