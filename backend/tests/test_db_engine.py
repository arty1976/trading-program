import pytest
from unittest.mock import patch, MagicMock
from sqlalchemy.exc import SQLAlchemyError

from backend.db.engine import check_db_connection, get_db, engine

def test_check_db_connection_success():
    with patch.object(engine, 'connect') as mock_connect:
        mock_conn = MagicMock()
        mock_connect.return_value.__enter__.return_value = mock_conn
        result = check_db_connection()
        assert result is True
        mock_conn.execute.assert_called_once()

def test_check_db_connection_failure():
    with patch.object(engine, 'connect') as mock_connect:
        mock_connect.side_effect = SQLAlchemyError("Connection failed")
        with pytest.raises(SQLAlchemyError):
            check_db_connection()

def test_get_db_yields_session_and_closes():
    gen = get_db()
    session = next(gen)
    assert session is not None
    
    original_close = session.close
    session.close = MagicMock(side_effect=original_close)
    
    with pytest.raises(StopIteration):
        next(gen)
        
    session.close.assert_called_once()
