"""Apply ordered, checksummed PostgreSQL archive schema migrations."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from dataclasses import dataclass
import hashlib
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    import psycopg

    try:
        # Use libpq's standard runtime configuration, never a DSN argument.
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
