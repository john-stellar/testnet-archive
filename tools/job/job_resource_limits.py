"""Durable job I/O budgets and isolated collector address-space/runtime ceilings."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import resource
import signal
import subprocess
import sys

if __package__:
    from .job_metrics import capture_child, record_child_report
else:
    from job_metrics import capture_child, record_child_report


@dataclass(frozen=True)
class ResourceLimits:
    memory_bytes: int = 1024**3
    disk_bytes: int = 128 * 1024**3
    network_bytes: int = 256 * 1024**3
    runtime_seconds: int = 86400

    def __post_init__(self):
        if any(type(value) is not int or not 0 < value <= 2**63 - 1
               for value in asdict(self).values()):
            raise ValueError("Job resource limits must be positive signed 64-bit integers")


def bounded_opener(store, job_id, token, limits, max_bytes, opener):
    """Reserve a complete response before allowing its payload to be read."""
    from testnet_archive import MAX_MANIFEST_BYTES, response_length

    def open_response(url):
        response = opener(url)
        try:
            # A chunked response can override Content-Length in HTTP clients.
            # Reject ambiguous framing before admitting any payload.
            if response.headers.get("Transfer-Encoding") is not None:
                raise ValueError("Unexpected transfer encoding")
            length = response_length(response, max_bytes)
            store.reserve_resources(job_id, token, length, length + MAX_MANIFEST_BYTES,
                                    limits.network_bytes, limits.disk_bytes)
        except BaseException:
            response.close()
            raise
        return response

    return open_response


def set_memory_limit(memory_bytes):
    soft, hard = resource.getrlimit(resource.RLIMIT_AS)
    limit = min([memory_bytes] + [n for n in (soft, hard) if n != resource.RLIM_INFINITY])
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def run_bounded_object(store, job_id, token, root, obj, max_bytes,
                       max_decoded_bytes, limits, *, parallel=False, resume=False):
    remaining = store.resource_time_remaining(job_id, token, limits.runtime_seconds)
    if remaining <= 0:
        raise ValueError("Job runtime budget exceeded")
    data = json.dumps(dict(database=str(store.database), lease_seconds=store.lease_seconds,
                           job_id=job_id, token=token, root=str(root), obj=obj,
                           max_bytes=max_bytes, max_decoded_bytes=max_decoded_bytes,
                           limits=asdict(limits), parallel=parallel, resume=resume))
    with subprocess.Popen([sys.executable, str(Path(__file__).resolve())],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as child:
        output = None
        try:
            output = child.communicate(data, timeout=remaining)
        except BaseException:
            child.terminate()
            try:
                output = child.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                output = child.communicate()
            raise
        finally:
            record_child_report(output[0] if isinstance(output, tuple) else None)
        if child.returncode:
            raise ValueError("Bounded collector failed")


class Interrupted(BaseException):
    """Terminate outside retry handlers while allowing collector cleanup."""


def child_main():
    def terminate(signum, frame):
        raise Interrupted()

    signal.signal(signal.SIGTERM, terminate)
    data = json.load(sys.stdin)
    limits = ResourceLimits(**data["limits"])
    set_memory_limit(limits.memory_bytes)

    # Import the collector only after setting the child address-space ceiling.
    import runpy
    from import_jobs import JobStore
    from testnet_archive import request

    worker = runpy.run_path(str((Path(__file__).resolve().parents[1] / "imports/import-job-worker.py")))
    store = JobStore(data["database"], lease_seconds=data["lease_seconds"])
    opener = bounded_opener(store, data["job_id"], data["token"], limits,
                            data["max_bytes"], request)
    with capture_child(sys.stdout):
        worker["collect_locked"](Path(data["root"]), data["obj"], data["max_bytes"],
                                 data["max_decoded_bytes"], parallel=data["parallel"],
                                 resume=data["resume"], opener=opener)


if __name__ == "__main__":
    child_main()
