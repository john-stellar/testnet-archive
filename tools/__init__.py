"""Locate topic-grouped tools while retaining existing flat import names."""

from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent
_GROUPS = ("account", "admin", "archive", "collection", "contract", "database", "estimate", "historical", "imports", "invocation", "job", "ledger", "object", "operation", "public", "publish", "reset", "storage", "testnet", "transaction", "verify", "worker",)
_GROUP_PATHS = {str(_ROOT / group) for group in _GROUPS}

# Topic folders contain common names such as http.py and statistics.py.
# Do not put them on the flat import path, including when running a CLI
# directly from a topic directory.
sys.path[:] = [entry for entry in sys.path if entry not in _GROUP_PATHS]
if str(_ROOT) not in sys.path:
    sys.path.append(str(_ROOT))

from importlib.util import spec_from_file_location


def _legacy_path(filename, group=None):
    """Resolve the original topic-prefixed name without basename ambiguity."""
    for topic in (group,) if group else _GROUPS:
        prefix = "import" if topic == "imports" else topic
        for separator in ("_", "-"):
            marker = prefix + separator
            if filename.startswith(marker):
                candidate = _ROOT / topic / filename[len(marker):]
                if candidate.is_file():
                    return candidate
    return None


def tool_path(filename):
    """Resolve a qualified tool path or an existing legacy filename."""
    parts = Path(filename).parts
    if len(parts) == 2 and parts[0] in _GROUPS:
        candidate = _ROOT.joinpath(*parts)
        if candidate.is_file():
            return candidate
    elif len(parts) == 1 and parts[0] not in (".", ".."):
        root_file = _ROOT / filename
        if root_file.is_file():
            return root_file
        legacy = _legacy_path(filename)
        if legacy is not None:
            return legacy
        matches = [_ROOT / group / filename for group in _GROUPS
                   if (_ROOT / group / filename).is_file()]
        if len(matches) == 1:
            return matches[0]
    raise FileNotFoundError(f"Expected one tool named {filename!r}")


class _LegacyToolFinder:
    """Preserve the existing flat imports after shortening topic filenames."""

    def find_spec(self, fullname, path=None, target=None):
        parts = fullname.split(".")
        if len(parts) == 1:
            name, group = parts[0], None
        elif len(parts) == 2 and parts[0] == "tools":
            name, group = parts[1], None
        elif len(parts) == 3 and parts[0] == "tools" and parts[1] in _GROUPS:
            name, group = parts[2], parts[1]
        else:
            return None
        candidate = _legacy_path(name + ".py", group)
        if candidate is not None:
            return spec_from_file_location(fullname, candidate)
        return None


# Resolve old import names only after ordinary Python modules have had a
# chance to resolve. Qualified tools.topic.module imports need no finder.
sys.meta_path.append(_LegacyToolFinder())
