import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from sqlalchemy.exc import SQLAlchemyError

from backend.db.session import init_db, engine, AsyncSessionLocal
# Alias get_session to get_db_session to satisfy the naming tip while using the actual implementation
from backend.db.session import get_session as get_db_session


@pytest.mark.asyncio
async def test_get_db_session_commits_on_success():
    mock_session = AsyncMock()
    mock_session.commit = AsyncMock()
    mock_session.rollback = AsyncMock()
    mock_session.close = AsyncMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    
    with patch("backend.db.session.AsyncSessionLocal", return_value=mock_session):
        async with get_db_session() as session:
            assert session == mock_session
            
        mock_session.commit.assert_awaited_once()
        mock_session.rollback.assert_not_awaited()
        mock_session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_db_session_rolls_back_on_sqlalchemy_error():
    mock_session = AsyncMock()
    mock_session.commit = AsyncMock()
    mock_session.rollback = AsyncMock()
    mock_session.close = AsyncMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    
    with patch("backend.db.session.AsyncSessionLocal", return_value=mock_session):
        with pytest.raises(SQLAlchemyError):
            async with get_db_session() as session:
                raise SQLAlchemyError("DB Error")
                
        mock_session.commit.assert_not_awaited()
        mock_session.rollback.assert_awaited_once()
        mock_session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_db_session_rolls_back_on_unexpected_error():
    mock_session = AsyncMock()
    mock_session.commit = AsyncMock()
    mock_session.rollback = AsyncMock()
    mock_session.close = AsyncMock()
    mock_session.__aenter__ = AsyncMock(return_value=mock_session)
    mock_session.__aexit__ = AsyncMock(return_value=False)
    
    with patch("backend.db.session.AsyncSessionLocal", return_value=mock_session):
        with pytest.raises(ValueError):
            async with get_db_session() as session:
                raise ValueError("Unexpected")
                
        mock_session.commit.assert_not_awaited()
        mock_session.rollback.assert_awaited_once()
        mock_session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_init_db():
    mock_engine = MagicMock()
    mock_conn = AsyncMock()
    
    class AsyncContextManagerMock:
        async def __aenter__(self):
            return mock_conn
        async def __aexit__(self, exc_type, exc_val, exc_tb):
            pass
            
    mock_engine.begin.return_value = AsyncContextManagerMock()
    
    with patch("backend.db.session.engine", mock_engine):
        await init_db()
        
    mock_conn.run_sync.assert_awaited_once()


def test_engine_exists():
    assert engine is not None
    assert AsyncSessionLocal is not None
