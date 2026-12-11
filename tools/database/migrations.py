"""Apply ordered, checksummed PostgreSQL archive schema migrations."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import re
import sys

from database_pool import connect_utc

MIGRATION_DIRECTORY = Path(__file__).resolve().parents[2] / "migrations" / "postgresql"
NAME = re.compile(r"([0-9]{4})-[a-z0-9]+(?:-[a-z0-9]+)*\.sql")
LOCK_ID = 741923105106


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    checksum: str
    sql: str


def load_migrations(directory=MIGRATION_DIRECTORY):
    migrations = []
    for path in sorted(Path(directory).glob("*.sql")):
        match = NAME.fullmatch(path.name)
        if not match or path.is_symlink() or not path.is_file():
            raise ValueError("Invalid migration filename or file type")
        raw = path.read_bytes()
        sql = raw.decode("utf-8")
        version = int(match[1])
        if version != len(migrations) + 1 or not sql.strip():
            raise ValueError("Migrations must be nonempty and sequential from 0001")
        migrations.append(Migration(version, path.name,
                                    hashlib.sha256(raw).hexdigest(), sql))
    if not migrations:
        raise ValueError("No migrations found")
    return migrations


def migrate(connection, directory=MIGRATION_DIRECTORY):
    """Apply all pending migrations in one locked transaction.

    Requires an idle autocommit connection to avoid reporting an uncommitted
    nested savepoint as a successful migration.
    """
    from psycopg.pq import TransactionStatus

    if not connection.autocommit or connection.info.transaction_status != TransactionStatus.IDLE:
        raise ValueError("Migration requires an idle autocommit connection")
    migrations = load_migrations(directory)
    expected = [(m.version, m.name, m.checksum) for m in migrations]
    applied = []
    with connection.transaction():
        connection.execute("SELECT pg_catalog.pg_advisory_xact_lock(%s)", (LOCK_ID,))
        connection.execute("""CREATE TABLE IF NOT EXISTS archive_schema_migrations (
            version INTEGER PRIMARY KEY CHECK (version > 0),
            name TEXT NOT NULL UNIQUE,
            checksum TEXT NOT NULL CHECK (length(checksum) = 64),
            applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        history = connection.execute(
            "SELECT version, name, checksum FROM archive_schema_migrations ORDER BY version"
        ).fetchall()
        if history != expected[:len(history)]:
            raise ValueError("Migration history differs from the version-controlled prefix")
        for migration in migrations[len(history):]:
            # Migration files are trusted repository code, not user input.
            # Keep all statements in the surrounding transaction.
            connection.execute(migration.sql, prepare=False)
            connection.execute(
                "INSERT INTO archive_schema_migrations (version, name, checksum) "
                "VALUES (%s, %s, %s)",
                (migration.version, migration.name, migration.checksum),
            )
            applied.append(migration.version)
    return applied


def deployment_options(environ):
    """Require an explicit remote target; never fall back to libpq defaults."""
    names = ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD")
    if any(not environ.get(name, "").strip() for name in names):
        raise ValueError("Incomplete migration deployment configuration")
    host = environ["PGHOST"]
    port = environ["PGPORT"]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]*", host):
        raise ValueError("Expected a single remote database host")
    if not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ValueError("Invalid database port")
    return dict(host=host, port=int(port), dbname=environ["PGDATABASE"],
                user=environ["PGUSER"], password=environ["PGPASSWORD"],
                sslmode="verify-full", sslrootcert="system", connect_timeout=10,
                options="-c role=archive_migration -c search_path=archive_internal,pg_catalog",
                autocommit=True)


def deploy(connection, database, login):
    """Validate the actual role-separated target before issuing any DDL."""
    identity = connection.execute(
        "SELECT current_database(), session_user, current_user, current_schemas(false)"
    ).fetchone()
    if identity != (database, login, "archive_migration", ["archive_internal", "pg_catalog"]):
        raise ValueError("Unexpected migration deployment target")
    safe_login = connection.execute(
        "SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole "
        "OR rolreplication OR rolbypassrls) FROM pg_catalog.pg_roles "
        "WHERE rolname = session_user"
    ).fetchone()
    owner = connection.execute(
        "SELECT nspowner = (SELECT oid FROM pg_catalog.pg_roles WHERE rolname = current_user) "
        "FROM pg_catalog.pg_namespace WHERE nspname = 'archive_internal'"
    ).fetchone()
    if safe_login != (True,) or owner != (True,) or login == "archive_migration":
        raise ValueError("Migration deployment requires a dedicated login and schema owner")
    return migrate(connection)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment", action="store_true",
                        help="Require the explicit TLS-verified deployment target and role")
    args = parser.parse_args()
    import psycopg

    try:
        # Use libpq's standard runtime configuration, never a DSN argument.
        if args.deployment:
            options = deployment_options(os.environ)
            with connect_utc(**options) as connection:
                applied = deploy(connection, options["dbname"], options["user"])
        else:
            with connect_utc(autocommit=True) as connection:
                applied = migrate(connection)
    except (OSError, ValueError, psycopg.Error):
        # Do not print connection details, SQL values, or credentials.
        print("Database migration failed; inspect the target and migration history.",
              file=sys.stderr)
        return 1
    print("Applied migrations: " + (", ".join(map(str, applied)) or "none"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
