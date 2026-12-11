"""Connect and check the production archive storage catalog."""

from contextlib import closing

from tools.database.pool import connect_utc
from tools.storage_environment import connect_storage, storage_settings


DSN_SETTING = "TESTNET_ARCHIVE_STORAGE_CATALOG_DSN"
ENVIRONMENT_SETTING = "TESTNET_ARCHIVE_STORAGE_ENVIRONMENT"


def production_catalog_dsn(environ):
    """Require an explicit, certificate-verified remote PostgreSQL identity."""
    from psycopg import Error
    from psycopg.conninfo import conninfo_to_dict

    dsn = environ.get(DSN_SETTING)
    try:
        if not isinstance(dsn, str) or not dsn.strip() or "\x00" in dsn:
            raise ValueError
        settings = conninfo_to_dict(dsn)
        hosts = settings.get("host", "").split(",")
        if (not all(host and not host.startswith(("/", "@")) for host in hosts)
                or not settings.get("dbname") or not settings.get("user")
                or settings.get("sslmode") != "verify-full"
                or "service" in settings):
            raise ValueError
    except (Error, ValueError):
        # Never include libpq diagnostics or connection strings in an error.
        raise ValueError(
            DSN_SETTING + " requires an explicit host, database, user, and sslmode=verify-full"
        ) from None
    return dsn


def connect_production_catalog(environ):
    """Open the production catalog with TLS, even with conflicting defaults."""
    if environ.get(ENVIRONMENT_SETTING) != "production":
        raise ValueError("Select production storage explicitly")
    return connect_utc(
        production_catalog_dsn(environ),
        sslmode="verify-full", gssencmode="disable", connect_timeout=5,
    )


def check_production(environ):
    """Check actual catalog and scoped bucket access without modifying either."""
    if environ.get(ENVIRONMENT_SETTING) != "production":
        raise ValueError("Select production storage explicitly")
    storage_settings(environ)
    with connect_production_catalog(environ) as connection:
        connection.execute("SET LOCAL statement_timeout = '5s'")
        connection.execute("SELECT 1 FROM archive_storage_objects LIMIT 0")
    # Release the database connection before performing object-storage I/O.
    storage = connect_storage(environ)
    with closing(storage.client) as client:
        client.list_objects_v2(
            Bucket=storage.bucket, Prefix=storage.prefix, MaxKeys=1,
        )
