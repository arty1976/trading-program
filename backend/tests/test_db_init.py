from backend.db import Base, get_db_session, engine, async_session_factory, models
from backend.db.base import Base as BaseFromBase
from backend.db.session import get_db_session as get_db_session_from_session
from backend.db.session import engine as engine_from_session
from backend.db.session import async_session_factory as factory_from_session

def test_exports():
    assert Base is BaseFromBase
    assert get_db_session is get_db_session_from_session
    assert engine is engine_from_session
    assert async_session_factory is factory_from_session
    assert models is not None
