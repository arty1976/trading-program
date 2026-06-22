"""Verified database backups with isolated restore-dry-run evidence."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from collections.abc import Callable, Sequence
from contextlib import closing
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy.engine import URL, Engine, make_url


KST = ZoneInfo("Asia/Seoul")


class BackupVerificationError(RuntimeError):
    """Raised when a backup cannot be proven restorable."""


class BackupEvidenceStatus(StrEnum):
    PASS = "PASS"


class DatabaseSnapshot(BaseModel):
    tables: list[str]
    row_counts: dict[str, int]
    schema_sha256: str
    alembic_revision: str | None = None


class BackupRestoreEvidence(BaseModel):
    evidence_id: str
    started_at: datetime
    completed_at: datetime
    status: BackupEvidenceStatus
    database_backend: str
    backup_path: str
    backup_sha256: str
    backup_size_bytes: int = Field(ge=1)
    source_integrity: str
    backup_integrity: str
    restore_dry_run_verified: bool
    temporary_restore_cleaned: bool
    source_snapshot: DatabaseSnapshot
    restored_snapshot: DatabaseSnapshot
    release_authorized: bool = False
    network_calls: int = 0
    order_api_calls: int = 0
    warnings: list[str] = Field(default_factory=list)


CommandRunner = Callable[..., subprocess.CompletedProcess[str]]


def create_verified_backup(
    *,
    database_url: str,
    backup_path: str | Path,
    evidence_path: str | Path,
    now_provider: Callable[[], datetime] | None = None,
    command_runner: CommandRunner = subprocess.run,
) -> BackupRestoreEvidence:
    """Create a backup, restore it in isolation, and write immutable JSON evidence."""
    now_provider = now_provider or (lambda: datetime.now(KST))
    started_at = _as_kst(now_provider())
    backup = Path(backup_path).expanduser().resolve()
    evidence = Path(evidence_path).expanduser().resolve()
    _validate_output_paths(backup, evidence)

    url = make_url(database_url)
    backend = url.get_backend_name()
    try:
        if backend == "sqlite":
            result = _create_sqlite_backup(url, backup)
        elif backend == "postgresql":
            result = _create_postgres_backup(
                url,
                backup,
                command_runner=command_runner,
            )
        else:
            raise BackupVerificationError(
                "Only SQLite and PostgreSQL backup verification is supported"
            )

        report = BackupRestoreEvidence(
            evidence_id=f"P4C-{uuid4().hex}",
            started_at=started_at,
            completed_at=_as_kst(now_provider()),
            status=BackupEvidenceStatus.PASS,
            database_backend=backend,
            backup_path=str(backup),
            backup_sha256=_file_sha256(backup),
            backup_size_bytes=backup.stat().st_size,
            source_integrity="ok",
            backup_integrity="ok",
            restore_dry_run_verified=True,
            temporary_restore_cleaned=True,
            source_snapshot=result[0],
            restored_snapshot=result[1],
            release_authorized=False,
            network_calls=0,
            order_api_calls=0,
            warnings=[
                "RESTORE_DRY_RUN_USED_ISOLATED_TARGET",
                "LIVE_AUTO_REMAINS_UNAUTHORIZED",
                "REAL_ORDER_CAPABILITY_REMAINS_DISABLED",
            ],
        )
        _write_evidence(evidence, report)
        return report
    except Exception:
        if backup.exists():
            backup.unlink()
        raise


def load_verified_evidence(evidence_path: str | Path) -> BackupRestoreEvidence:
    """Load PASS evidence and re-hash its referenced backup before restore marking."""
    evidence_file = Path(evidence_path).expanduser().resolve()
    try:
        report = BackupRestoreEvidence.model_validate_json(
            evidence_file.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise BackupVerificationError("Backup evidence is missing or invalid") from exc
    backup = Path(report.backup_path)
    if not backup.is_file():
        raise BackupVerificationError("Backup artifact referenced by evidence is missing")
    if _file_sha256(backup) != report.backup_sha256:
        raise BackupVerificationError("Backup artifact SHA-256 no longer matches evidence")
    return report


def _create_sqlite_backup(
    url: URL,
    backup: Path,
) -> tuple[DatabaseSnapshot, DatabaseSnapshot]:
    database = url.database
    if not database or database == ":memory:":
        raise BackupVerificationError("File-backed SQLite is required for backup evidence")
    source = Path(database).expanduser()
    if not source.is_absolute():
        source = (Path.cwd() / source).resolve()
    else:
        source = source.resolve()
    if not source.is_file():
        raise BackupVerificationError("SQLite source database does not exist")
    if source == backup:
        raise BackupVerificationError("Backup path must differ from the source database")

    backup.parent.mkdir(parents=True, exist_ok=True)
    source_snapshot = _sqlite_snapshot(source)
    with closing(sqlite3.connect(source)) as source_connection:
        if _sqlite_integrity(source_connection) != "ok":
            raise BackupVerificationError("SQLite source integrity check failed")
        with closing(sqlite3.connect(backup)) as backup_connection:
            source_connection.backup(backup_connection)

    with closing(sqlite3.connect(backup)) as backup_connection:
        if _sqlite_integrity(backup_connection) != "ok":
            raise BackupVerificationError("SQLite backup integrity check failed")

    restore_target = backup.parent / f".{backup.name}.restore-{uuid4().hex}.db"
    try:
        with closing(sqlite3.connect(backup)) as backup_connection:
            with closing(sqlite3.connect(restore_target)) as restore_connection:
                backup_connection.backup(restore_connection)
        restored_snapshot = _sqlite_snapshot(restore_target)
        if source_snapshot != restored_snapshot:
            raise BackupVerificationError(
                "SQLite restored schema or row counts differ from source"
            )
    finally:
        restore_target.unlink(missing_ok=True)
    return source_snapshot, restored_snapshot


def _sqlite_integrity(connection: sqlite3.Connection) -> str:
    row = connection.execute("PRAGMA integrity_check").fetchone()
    return str(row[0]).lower() if row else "missing"


def _sqlite_snapshot(path: Path) -> DatabaseSnapshot:
    with closing(sqlite3.connect(path)) as connection:
        table_rows = connection.execute(
            "SELECT name, sql FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        tables = [str(row[0]) for row in table_rows]
        schema_payload = [(str(name), str(sql or "")) for name, sql in table_rows]
        counts = {
            table: int(
                connection.execute(
                    f'SELECT COUNT(*) FROM "{table.replace(chr(34), chr(34) * 2)}"'
                ).fetchone()[0]
            )
            for table in tables
        }
        revision = None
        if "alembic_version" in tables:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            revision = str(row[0]) if row else None
    return DatabaseSnapshot(
        tables=tables,
        row_counts=counts,
        schema_sha256=_json_sha256(schema_payload),
        alembic_revision=revision,
    )


def _create_postgres_backup(
    url: URL,
    backup: Path,
    *,
    command_runner: CommandRunner,
) -> tuple[DatabaseSnapshot, DatabaseSnapshot]:
    pg_dump = _resolve_postgres_tool("pg_dump")
    pg_restore = _resolve_postgres_tool("pg_restore")
    sync_url = _postgres_sync_url(url)
    source_engine = sa.create_engine(sync_url, pool_pre_ping=True)
    admin_engine = sa.create_engine(
        sync_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        pool_pre_ping=True,
    )
    verify_database = f"quant_p4c_verify_{uuid4().hex}"
    verify_engine: Engine | None = None
    created = False
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = url.password
    args = _postgres_connection_args(url)
    backup.parent.mkdir(parents=True, exist_ok=True)
    try:
        with source_engine.connect() as connection:
            can_create = connection.execute(
                sa.text(
                    "SELECT rolcreatedb FROM pg_roles WHERE rolname = CURRENT_USER"
                )
            ).scalar_one()
            if not can_create:
                raise BackupVerificationError(
                    "PostgreSQL role requires CREATEDB for isolated restore verification"
                )
            source_snapshot = _postgres_snapshot(connection)

        _run_postgres_command(
            command_runner,
            [pg_dump, *args, "-F", "c", "-b", "-f", str(backup), str(url.database)],
            env,
        )
        quoted = admin_engine.dialect.identifier_preparer.quote(verify_database)
        with admin_engine.connect() as connection:
            connection.execute(sa.text(f"CREATE DATABASE {quoted}"))
        created = True

        _run_postgres_command(
            command_runner,
            [pg_restore, *args, "-d", verify_database, str(backup)],
            env,
        )
        verify_engine = sa.create_engine(sync_url.set(database=verify_database))
        with verify_engine.connect() as connection:
            restored_snapshot = _postgres_snapshot(connection)
        if source_snapshot != restored_snapshot:
            raise BackupVerificationError(
                "PostgreSQL restored schema or row counts differ from source"
            )
        return source_snapshot, restored_snapshot
    finally:
        if verify_engine is not None:
            verify_engine.dispose()
        if created:
            quoted = admin_engine.dialect.identifier_preparer.quote(verify_database)
            with admin_engine.connect() as connection:
                connection.execute(sa.text(f"DROP DATABASE {quoted} WITH (FORCE)"))
        admin_engine.dispose()
        source_engine.dispose()


def _postgres_snapshot(connection: sa.Connection) -> DatabaseSnapshot:
    inspector = sa.inspect(connection)
    tables = sorted(inspector.get_table_names(schema="public"))
    metadata: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for table_name in tables:
        columns = [
            {
                "name": item["name"],
                "type": str(item["type"]),
                "nullable": bool(item["nullable"]),
                "default": str(item.get("default")),
            }
            for item in inspector.get_columns(table_name, schema="public")
        ]
        indexes = sorted(
            inspector.get_indexes(table_name, schema="public"),
            key=lambda item: str(item.get("name")),
        )
        metadata.append(
            {
                "table": table_name,
                "columns": columns,
                "pk": inspector.get_pk_constraint(table_name, schema="public"),
                "unique": inspector.get_unique_constraints(table_name, schema="public"),
                "foreign_keys": inspector.get_foreign_keys(table_name, schema="public"),
                "indexes": indexes,
            }
        )
        quoted = connection.dialect.identifier_preparer.quote(table_name)
        counts[table_name] = int(
            connection.execute(sa.text(f'SELECT COUNT(*) FROM "public".{quoted}')).scalar_one()
        )
    revision = None
    if "alembic_version" in tables:
        revision = connection.execute(
            sa.text("SELECT version_num FROM alembic_version")
        ).scalar_one_or_none()
    return DatabaseSnapshot(
        tables=tables,
        row_counts=counts,
        schema_sha256=_json_sha256(metadata),
        alembic_revision=str(revision) if revision is not None else None,
    )


def _postgres_sync_url(url: URL) -> URL:
    return url.set(drivername="postgresql+psycopg")


def _postgres_connection_args(url: URL) -> list[str]:
    args = ["-h", url.host or "localhost", "-p", str(url.port or 5432)]
    if url.username:
        args.extend(["-U", url.username])
    return args


def _run_postgres_command(
    runner: CommandRunner,
    command: Sequence[str],
    env: dict[str, str],
) -> None:
    try:
        runner(
            list(command),
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception as exc:
        raise BackupVerificationError("PostgreSQL backup/restore command failed") from exc


def _resolve_postgres_tool(tool_name: str) -> str:
    executable = f"{tool_name}.exe" if os.name == "nt" else tool_name
    configured = os.environ.get("POSTGRES_BIN") or os.environ.get("P2_POSTGRES_BIN")
    if configured:
        candidate = Path(configured) / executable
        if candidate.is_file():
            return str(candidate)
        raise BackupVerificationError(f"{tool_name} is unavailable in POSTGRES_BIN")
    resolved = shutil.which(tool_name)
    if resolved:
        return resolved
    raise BackupVerificationError(f"{tool_name} is unavailable")


def _validate_output_paths(backup: Path, evidence: Path) -> None:
    if backup == evidence:
        raise BackupVerificationError("Backup and evidence paths must differ")
    if backup.exists() or evidence.exists():
        raise BackupVerificationError("Backup and evidence paths must not already exist")
    evidence.parent.mkdir(parents=True, exist_ok=True)


def _write_evidence(path: Path, report: BackupRestoreEvidence) -> None:
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _as_kst(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=KST)
    return value.astimezone(KST)
