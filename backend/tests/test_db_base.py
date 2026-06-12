from backend.db.base import Base

def test_base_metadata_naming_convention():
    convention = Base.metadata.naming_convention
    assert convention["ix"] == "ix_%(column_0_label)s"
    assert convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"
    assert convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"
    assert convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    assert convention["pk"] == "pk_%(table_name)s"

def test_db_init_exports():
    from backend.db import Base as ExportedBase, get_db_session, engine
    assert ExportedBase is Base
    assert callable(get_db_session)
    assert engine is not None
