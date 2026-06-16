import pytest
from unittest.mock import patch, MagicMock, AsyncMock
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    env_vars = [
        "TRADING_MODE", "KIS_ENV", "KIS_APP_KEY", "KIS_APP_SECRET",
        "KIS_ACCOUNT_NO", "DATABASE_URL", "DAILY_LOSS_LIMIT",
        "MAX_POSITION_WEIGHT", "MAX_PORTFOLIO_ITEMS", "LOG_LEVEL", "TZ",
        "KIS_ACCOUNT_PASSWORD"
    ]
    for var in env_vars:
        monkeypatch.delenv(var, raising=False)


class TestCreateEngine:
    def test_sqlite_engine(self):
        from backend.config import Settings
        settings = Settings(_env_file=None, DATABASE_URL="sqlite+aiosqlite:///:memory:")
        with patch("backend.db.session.get_settings", return_value=settings):
            from backend.db.session import _create_engine
            engine = _create_engine()
            assert "sqlite" in engine.url.drivername

    def test_postgres_engine(self):
        from backend.config import Settings
        settings = Settings(_env_file=None, DATABASE_URL="postgresql+asyncpg://user:pass@localhost/db")
        with patch("backend.db.session.get_settings", return_value=settings):
            from backend.db.session import _create_engine
            engine = _create_engine()
            assert "postgresql" in engine.url.drivername
            assert engine.pool.size() == 5


class TestAsyncSessionFactory:
    def test_factory_returns_session(self):
        from backend.db.session import async_session_factory
        mock_session = MagicMock()
        with patch("backend.db.session.AsyncSessionLocal", return_value=mock_session):
            result = async_session_factory()
            assert result is mock_session


class TestSessionContextManager:
    @pytest.mark.asyncio
    async def test_get_db_session_success(self):
        from backend.db.session import get_db_session

        mock_session = AsyncMock(spec=AsyncSession)

        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_session
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        with patch("backend.db.session.async_session_factory", return_value=AsyncContextManagerMock()):
            async with get_db_session() as session:
                assert session is mock_session
            mock_session.commit.assert_awaited_once()
            mock_session.rollback.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_get_db_session_rollback_on_sqlalchemy_error(self):
        from backend.db.session import get_db_session

        mock_session = AsyncMock(spec=AsyncSession)

        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_session
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        with patch("backend.db.session.async_session_factory", return_value=AsyncContextManagerMock()):
            with pytest.raises(SQLAlchemyError):
                async with get_db_session() as session:
                    raise SQLAlchemyError("DB Error")
            mock_session.commit.assert_not_awaited()
            mock_session.rollback.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_get_db_session_rollback_on_generic_error(self):
        from backend.db.session import get_db_session

        mock_session = AsyncMock(spec=AsyncSession)

        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_session
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        with patch("backend.db.session.async_session_factory", return_value=AsyncContextManagerMock()):
            with pytest.raises(ValueError):
                async with get_db_session() as session:
                    raise ValueError("Generic Error")
            mock_session.commit.assert_not_awaited()
            mock_session.rollback.assert_awaited_once()


class TestDatabaseHelpers:
    @pytest.mark.asyncio
    async def test_create_test_schema(self):
        from backend.db.session import create_test_schema

        mock_conn = AsyncMock()
        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        mock_engine = MagicMock()
        mock_engine.begin.return_value = AsyncContextManagerMock()

        await create_test_schema(target_engine=mock_engine)

        mock_conn.run_sync.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_init_db(self):
        from backend.db.session import init_db

        mock_verify = AsyncMock()
        with patch("backend.db.migration_guard.verify_database_revision", mock_verify):
            await init_db()

        mock_verify.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_test_connection_success(self):
        from backend.db.session import test_connection

        mock_conn = AsyncMock()
        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        mock_engine = MagicMock()
        mock_engine.connect.return_value = AsyncContextManagerMock()

        with patch("backend.db.session.engine", mock_engine):
            result = await test_connection()

        assert result is True
        mock_conn.execute.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_test_connection_failure(self):
        from backend.db.session import test_connection

        mock_conn = AsyncMock()
        mock_conn.execute.side_effect = Exception("Connection failed")

        class AsyncContextManagerMock:
            async def __aenter__(self):
                return mock_conn
            async def __aexit__(self, exc_type, exc_val, exc_tb):
                pass

        mock_engine = MagicMock()
        mock_engine.connect.return_value = AsyncContextManagerMock()

        with patch("backend.db.session.engine", mock_engine):
            with pytest.raises(Exception, match="Connection failed"):
                await test_connection()
