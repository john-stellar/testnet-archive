"""Durable PostgreSQL index of successfully published archive object locations."""

from dataclasses import dataclass
from urllib.parse import urlsplit

if __package__:
    from .object_storage import validate_key
else:
    from object_storage import validate_key


SCHEMA = """
CREATE TABLE IF NOT EXISTS archive_storage_objects (
    endpoint TEXT NOT NULL CHECK (endpoint <> ''),
    bucket TEXT NOT NULL CHECK (bucket <> ''),
    object_key TEXT NOT NULL CHECK (object_key <> ''),
    archive_key TEXT NOT NULL CHECK (archive_key <> ''),
    size_bytes BIGINT NOT NULL CHECK (size_bytes >= 0),
    version_id TEXT CHECK (version_id <> ''),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (endpoint, bucket, object_key)
)
"""

FIELDS = "endpoint, bucket, object_key, archive_key, size_bytes, version_id"


@dataclass(frozen=True)
class StorageLocation:
    endpoint: str
    bucket: str
    object_key: str
    archive_key: str
    size_bytes: int
    version_id: str | None = None

    def __post_init__(self):
        parsed = urlsplit(self.endpoint)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.query or parsed.fragment):
            raise ValueError("Invalid storage endpoint")
        if (not isinstance(self.bucket, str) or not self.bucket
                or "/" in self.bucket or any(c.isspace() or ord(c) < 32 for c in self.bucket)):
            raise ValueError("Invalid storage bucket")
        validate_key(self.object_key)
        validate_key(self.archive_key)
        if type(self.size_bytes) is not int or not 0 <= self.size_bytes < 2**63:
            raise ValueError("Invalid stored object size")
        if self.version_id is not None and (
                not isinstance(self.version_id, str) or not self.version_id
                or "\x00" in self.version_id):
            raise ValueError("Invalid storage object version")

    def values(self):
        return (self.endpoint, self.bucket, self.object_key, self.archive_key,
                self.size_bytes, self.version_id)


class StorageCatalog:
    """Use a dedicated psycopg connection at the default READ COMMITTED isolation."""

    def __init__(self, connection):
        self.connection = connection

    def initialize(self):
        with self.connection.transaction():
            self.connection.execute(SCHEMA)
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS archive_storage_objects_archive_key_idx "
                "ON archive_storage_objects (archive_key)"
            )

    def record(self, location):
        """Persist immutable location metadata; exact retries are idempotent."""
        with self.connection.transaction():
            self.connection.execute(
                "INSERT INTO archive_storage_objects (" + FIELDS + ") "
                "VALUES (%s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (endpoint, bucket, object_key) DO NOTHING",
                location.values(),
            )
            row = self.connection.execute(
                "SELECT " + FIELDS + " FROM archive_storage_objects "
                "WHERE endpoint = %s AND bucket = %s AND object_key = %s",
                location.values()[:3],
            ).fetchone()
            if row != location.values():
                raise ValueError("Conflicting archive storage location")
        return location

    def locations(self, archive_key):
        validate_key(archive_key)
        with self.connection.transaction():
            rows = self.connection.execute(
                "SELECT " + FIELDS + " FROM archive_storage_objects "
                "WHERE archive_key = %s ORDER BY endpoint, bucket, object_key",
                (archive_key,),
            ).fetchall()
        return [StorageLocation(*row) for row in rows]


class CatalogedS3Storage:
    """Record successful conditional S3 puts before acknowledging them.

    Storage and PostgreSQL do not share a transaction. A database failure
    propagates and may leave an unindexed immutable object; replay using
    put_or_verify with the same trusted input, never overwrite.
    """

    def __init__(self, storage, catalog):
        self.storage = storage
        self.catalog = catalog

    def head(self, key):
        return self.storage.head(key)

    def open(self, key):
        return self.storage.open(key)

    def list(self, prefix=""):
        return self.storage.list(prefix)

    def location(self, info):
        return StorageLocation(
            self.storage.client.meta.endpoint_url, self.storage.bucket,
            self.storage.prefix + info.key, info.key, info.size_bytes,
            info.version_id,
        )

    def put(self, key, source):
        return self._record(key, self.storage.put(key, source))

    def put_or_verify(self, key, source):
        """Replay remote publication and record the verified location."""
        return self._record(key, self.storage.put_or_verify(key, source))

    def _record(self, key, info):
        if info.key != key:
            raise ValueError("Storage returned an unexpected object key")
        self.catalog.record(self.location(info))
        return info
