from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession


async def execute_upsert(
    session: AsyncSession,
    model: type[Any],
    values: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    *,
    conflict_columns: Sequence[str],
    update_columns: Sequence[str] = (),
) -> int:
    dialect_name = session.get_bind().dialect.name
    if dialect_name == "sqlite":
        statement = sqlite_insert(model).values(values)
    elif dialect_name == "postgresql":
        statement = postgresql_insert(model).values(values)
    else:
        raise RuntimeError(
            f"DB-native upsert is not implemented for dialect '{dialect_name}'"
        )

    if update_columns:
        statement = statement.on_conflict_do_update(
            index_elements=list(conflict_columns),
            set_={name: getattr(statement.excluded, name) for name in update_columns},
        )
    else:
        statement = statement.on_conflict_do_nothing(
            index_elements=list(conflict_columns)
        )

    result = await session.execute(statement)
    return max(result.rowcount or 0, 0)
