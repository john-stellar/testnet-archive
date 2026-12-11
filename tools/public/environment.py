"""Validate public service configuration before opening external connections."""

from dataclasses import dataclass
import os
from urllib.parse import urlsplit

from tools.database.pool import PoolSettings, query_timeout_ms


def _optional_dsn(env, name):
    value = env.get(name)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Invalid database connection setting: " + name)
    try:
        from psycopg import Error
        from psycopg.conninfo import conninfo_to_dict
    except ImportError:
        raise ValueError("PostgreSQL support required for " + name) from None
    try:
        if not conninfo_to_dict(value):
            raise ValueError
    except (Error, ValueError):
        # libpq diagnostics can include portions of the connection string.
        raise ValueError("Invalid database connection setting: " + name) from None
    return value


@dataclass(frozen=True, repr=False)
class PublicEnvironment:
    public_dsn: str | None
    search_dsn: str | None
    evidence_dsn: str | None


def validate_public_api_environment(environ=None):
    """Check optional DSNs and bounded query/pool settings without connecting."""
    env = os.environ if environ is None else environ
    PoolSettings.from_environment(env)
    query_timeout_ms(env)
    return PublicEnvironment(
        _optional_dsn(env, "TESTNET_ARCHIVE_PUBLIC_DSN"),
        _optional_dsn(env, "TESTNET_ARCHIVE_PUBLIC_SEARCH_DSN"),
        _optional_dsn(env, "ARCHIVE_EVIDENCE_DSN"),
    )


def validate_download_origin(origin):
    """Validate the retained-publication origin without issuing a request."""
    if not isinstance(origin, str) or not origin:
        raise ValueError("ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN is required")
    try:
        if any(char.isspace() or ord(char) < 32 for char in origin):
            raise ValueError
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment or parsed.path not in ("", "/")
                or parsed.port not in (None, 443)
                or parsed.hostname in ("aws-public-blockchain.s3.amazonaws.com", "localhost")
                or parsed.hostname.endswith(".localhost")):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN") from None
    return parsed
