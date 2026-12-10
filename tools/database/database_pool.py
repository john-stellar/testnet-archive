"""Bounded, process-local PostgreSQL connection pooling."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import partial
import os
import re
import sqlite3
from time import monotonic


PREFIX = "TESTNET_ARCHIVE_DB_POOL_"


def _integer(env, name, default, minimum, maximum, *, prefix=PREFIX):
    value = env.get(prefix + name, str(default))
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,6}", value):
        raise ValueError("Invalid database pool setting: " + name)
    number = int(value)
    if not minimum <= number <= maximum:
        raise ValueError("Database pool setting out of range: " + name)
    return number


def query_timeout_ms(environ=None):
    """Return a positive, bounded public database execution budget."""
    env = os.environ if environ is None else environ
    return _integer(env, "QUERY_TIMEOUT_MS", 5000, 1, 60000,
                    prefix="TESTNET_ARCHIVE_DB_")


@dataclass(frozen=True)
class PoolSettings:
    min_size: int
    max_size: int
    timeout: int
    max_waiting: int
    max_idle: int
    max_lifetime: int

    @classmethod
    def from_environment(cls, environ=None):
        env = os.environ if environ is None else environ
        settings = cls(
            _integer(env, "MIN_SIZE", 1, 1, 64),
            _integer(env, "MAX_SIZE", 4, 1, 64),
            _integer(env, "TIMEOUT_SECONDS", 5, 1, 60),
            _integer(env, "MAX_WAITING", 16, 1, 1024),
            _integer(env, "MAX_IDLE_SECONDS", 300, 1, 3600),
            _integer(env, "MAX_LIFETIME_SECONDS", 1800, 1, 86400),
        )
        if settings.min_size > settings.max_size:
            raise ValueError("Database pool minimum exceeds maximum")
        return settings


def configure_utc(connection):
    """Set UTC on an idle connection without leaving a transaction open."""
    with connection.transaction():
        connection.execute("SET TIME ZONE 'UTC'")


@contextmanager
def connect_utc(dsn="", **kwargs):
    """Open a direct PostgreSQL connection with explicit UTC session time."""
    import psycopg

    with psycopg.connect(dsn, **kwargs) as connection:
        configure_utc(connection)
        yield connection


def configure_public_session(connection, *, timeout_ms):
    """Install session limits on creation and restore them after each lease."""
    with connection.transaction():
        connection.execute("SET TIME ZONE 'UTC'")
        connection.execute(
            "SELECT set_config('statement_timeout', %s, false)",
            (str(timeout_ms) + "ms",),
        )


@contextmanager
def connect_public(dsn="", *, environ=None, **kwargs):
    """Open a direct public PostgreSQL session with a server-side timeout."""
    import psycopg

    timeout_ms = query_timeout_ms(environ)
    kwargs.setdefault("connect_timeout", 5)
    with psycopg.connect(dsn, **kwargs) as connection:
        configure_public_session(connection, timeout_ms=timeout_ms)
        yield connection


@contextmanager
def connect_public_sqlite(uri, *, environ=None):
    """Bound a read-only SQLite snapshot, including cursor iteration."""
    timeout = query_timeout_ms(environ) / 1000
    with closing(sqlite3.connect(uri, uri=True, timeout=min(timeout, 5))) as connection:
        deadline = monotonic() + timeout
        connection.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        try:
            yield connection
        finally:
            connection.set_progress_handler(None, 0)


@contextmanager
def open_database_pool(dsn, *, environ=None):
    """Own one pool per process and database identity; close it on shutdown.

    Callers borrow connections with pool.connection(), which commits or
    rolls back the transaction and returns the connection on context exit.
    Do not hold a lease while performing network or object-storage I/O.
    """
    settings = PoolSettings.from_environment(environ)
    configure = partial(configure_public_session, timeout_ms=query_timeout_ms(environ))
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError("A PostgreSQL connection string is required")
    # The optional dependency is not needed by existing SQLite tools.
    from psycopg_pool import ConnectionPool

    pool = ConnectionPool(
        conninfo=dsn,
        min_size=settings.min_size,
        max_size=settings.max_size,
        timeout=settings.timeout,
        max_waiting=settings.max_waiting,
        max_idle=settings.max_idle,
        max_lifetime=settings.max_lifetime,
        kwargs={"connect_timeout": settings.timeout},
        configure=configure,
        reset=configure,
        check=ConnectionPool.check_connection,
        open=False,
    )
    try:
        pool.open(wait=True, timeout=settings.timeout)
        yield pool
    finally:
        pool.close()
