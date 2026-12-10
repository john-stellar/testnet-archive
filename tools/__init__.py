"""Locate topic-grouped tools while retaining existing flat import names."""

from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent
_GROUPS = ("account", "admin", "archive", "collection", "contract", "database", "estimate", "historical", "imports", "invocation", "job", "ledger", "object", "operation", "public", "publish", "reset", "storage", "testnet", "transaction", "verify", "worker",)

# Keep both tools.module and direct module imports working for existing callers.
for _directory in (_ROOT, *(_ROOT / name for name in _GROUPS)):
    _path = str(_directory)
    if _path not in __path__:
        __path__.append(_path)
    if _path not in sys.path:
        sys.path.append(_path)


def tool_path(filename):
    """Resolve a tool's filename in the root or one of its topic directories."""
    candidates = [_ROOT / filename, *(_ROOT / name / filename for name in _GROUPS)]
    matches = [path for path in candidates if path.is_file()]
    if len(matches) != 1:
        raise FileNotFoundError(f"Expected one tool named {filename!r}")
    return matches[0]
