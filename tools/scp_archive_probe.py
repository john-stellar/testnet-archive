"""Observe public Testnet history archive metadata and SCP object availability."""
from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[1]))
import tools as _tools  # Configure grouped tool imports.

import json
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOTS = tuple(
    f"https://history.stellar.org/prd/core-testnet/core_testnet_{i:03d}"
    for i in range(1, 4)
)
STATE_PATH = ".well-known/stellar-history.json"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def checkpoint_path(kind, ledger):
    if kind not in ("ledger", "scp") or type(ledger) is not int:
        raise ValueError("invalid checkpoint")
    if not 63 <= ledger <= 0xffffffff or ledger % 64 != 63:
        raise ValueError("invalid checkpoint")
    key = f"{ledger:08x}"
    return f"{kind}/{key[:2]}/{key[2:4]}/{key[4:6]}/{kind}-{key}.xdr.gz"


def request(url, metadata=False):
    headers = {"Accept-Encoding": "identity"}
    if not metadata:
        headers["Range"] = "bytes=0-0"
    try:
        with build_opener(NoRedirect()).open(
            Request(url, headers=headers), timeout=10
        ) as response:
            result = {"http_status": response.status}
            if metadata:
                raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise ValueError("state exceeds size limit")
                state = json.loads(raw)
                if not isinstance(state, dict):
                    raise ValueError("state is not an object")
                result["current_ledger"] = state.get("currentLedger")
                result["network_passphrase"] = state.get("networkPassphrase")
            else:
                result["body_byte_observed"] = bool(response.read(1))
            return result
    except HTTPError as exc:
        exc.close()
        return {"http_status": exc.code}
    except (URLError, OSError, ValueError) as exc:
        return {"error": str(exc)}


def inspect(root, fetch=request):
    state = fetch(f"{root}/{STATE_PATH}", metadata=True)
    latest = state.get("current_ledger")
    checkpoints = {63}
    if type(latest) is int and 63 <= latest <= 0xffffffff and latest % 64 == 63:
        checkpoints.add(latest)
    observations = []
    for ledger in sorted(checkpoints):
        for kind in ("ledger", "scp"):
            path = checkpoint_path(kind, ledger)
            observations.append({
                "checkpoint": ledger, "kind": kind, "path": path,
                **fetch(f"{root}/{path}"),
            })
    return {"root": root, "state": state, "observations": observations}


def main():
    print(json.dumps({
        "observed_at_utc": datetime.now(timezone.utc).isoformat(),
        "archives": [inspect(root) for root in ROOTS],
        "scope": "availability observations only; no reset or consensus authentication",
    }, indent=2))


if __name__ == "__main__":
    main()
