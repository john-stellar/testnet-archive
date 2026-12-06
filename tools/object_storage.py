"""Provider-independent, immutable object storage for archive bytes."""

from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat
import tempfile
from typing import BinaryIO, Iterable, Iterator, Protocol

COPY_BUFFER = 1024 * 1024
_STAGE_PREFIX = ".object-stage-"


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size_bytes: int
    version_id: str | None = None


def validate_key(key: str) -> str:
    """Require portable, relative POSIX keys without normalization or traversal."""
    if (not isinstance(key, str) or not key or "\\" in key
            or any(ord(char) < 32 or ord(char) == 127 for char in key)
            or any(part in ("", ".", "..") or part.startswith(_STAGE_PREFIX)
                   for part in key.split("/"))):
        raise ValueError("Invalid object key")
    return key


def validate_prefix(prefix: str) -> str:
    if prefix == "":
        return prefix
    if not isinstance(prefix, str):
        raise ValueError("Invalid object prefix")
    validate_key(prefix.removesuffix("/"))
    return prefix


class ObjectStorage(Protocol):
    """Portable storage contract; SDK handles and credentials stay in adapters.

    Missing objects raise FileNotFoundError, existing destination objects
    raise FileExistsError, and other I/O failures propagate. A put must
    publish the complete byte stream atomically without replacing an object.
    """

    def head(self, key: str) -> ObjectInfo: ...

    def open(self, key: str) -> BinaryIO: ...

    def put(self, key: str, source: BinaryIO) -> ObjectInfo: ...

    def list(self, prefix: str = "") -> Iterator[ObjectInfo]: ...


class LocalObjectStorage:
    """Reference adapter rooted in an existing operator-controlled directory.

    Like the archive's other local utilities, this assumes a trusted root
    and parent directories that are not writable by hostile users.
    """

    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Object storage root must be a directory")

    def _path(self, key, *, create_parents=False):
        parts = validate_key(key).split("/")
        current = self.root
        for part in parts[:-1]:
            current = current / part
            if create_parents:
                try:
                    current.mkdir(mode=0o700)
                except FileExistsError:
                    pass
            info = current.lstat()
            if not stat.S_ISDIR(info.st_mode):
                raise ValueError("Object key parent is not a regular directory")
        return current / parts[-1]

    @staticmethod
    def _regular(path):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Object is not a regular file")
        return info

    def head(self, key):
        return ObjectInfo(key, self._regular(self._path(key)).st_size)

    def open(self, key):
        path = self._path(key)
        self._regular(path)
        return path.open("rb")

    def put(self, key, source):
        target = self._path(key, create_parents=True)
        if os.path.lexists(target):
            raise FileExistsError(key)
        # Stage beside the destination, then link exclusively. Unlike an
        # ordinary rename, link never replaces a concurrently published key.
        fd, name = tempfile.mkstemp(prefix=_STAGE_PREFIX, dir=target.parent)
        stage = Path(name)
        try:
            with os.fdopen(fd, "wb") as outgoing:
                shutil.copyfileobj(source, outgoing, COPY_BUFFER)
                outgoing.flush()
                os.fsync(outgoing.fileno())
                size = outgoing.tell()
            os.link(stage, target)
            return ObjectInfo(key, size)
        finally:
            stage.unlink()

    def list(self, prefix=""):
        prefix = validate_prefix(prefix)

        def fail(error):
            raise error

        for directory, dirs, files in os.walk(self.root, onerror=fail, followlinks=False):
            dirs.sort()
            for name in dirs:
                if (Path(directory) / name).is_symlink():
                    raise ValueError("Symlink in object storage directory")
            for name in sorted(files):
                if name.startswith(_STAGE_PREFIX):
                    continue
                path = Path(directory) / name
                key = path.relative_to(self.root).as_posix()
                if key.startswith(prefix):
                    yield self.head(key)


def copy_objects(source: ObjectStorage, destination: ObjectStorage, keys: Iterable[str]):
    """Stream selected keys between adapters without provider-specific calls.

    Existing destination objects are never overwritten. An error propagates;
    objects already copied remain. Snapshot verification and publication are
    the caller's responsibility.
    """
    for key in keys:
        validate_key(key)
        with source.open(key) as incoming:
            destination.put(key, incoming)
