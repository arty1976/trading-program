from backend.db.base import Base, naming_convention

def test_naming_convention_keys():
    expected_keys = {"ix", "uq", "ck", "fk", "pk"}
    assert set(naming_convention.keys()) == expected_keys

def test_naming_convention_values():
    assert naming_convention["ix"] == "ix_%(column_0_label)s"
    assert naming_convention["uq"] == "uq_%(table_name)s_%(column_0_name)s"
    assert naming_convention["ck"] == "ck_%(table_name)s_%(constraint_name)s"
    assert naming_convention["fk"] == "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    assert naming_convention["pk"] == "pk_%(table_name)s"

def test_base_metadata_naming_convention():
    assert Base.metadata.naming_convention == naming_convention
