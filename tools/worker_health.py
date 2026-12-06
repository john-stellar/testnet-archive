"""Optional loopback-only HTTP liveness probe for the import worker."""

from contextlib import ExitStack, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from threading import Thread

PORT_ENV = "TESTNET_ARCHIVE_WORKER_HEALTH_PORT"
ROUTE = "/healthz"


class HealthHandler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(2)

    def log_message(self, format, *args):
        # Health checks must not flood the import journal with access logs.
        pass

    def respond(self, status, body, *, allow=None):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if allow:
            self.send_header("Allow", allow)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if self.path != ROUTE:
            self.respond(404, b'{"error":"not found"}')
        else:
            self.respond(200, b'{"status":"ok"}')

    do_HEAD = do_GET

    def do_POST(self):
        self.respond(405, b'{"error":"method not allowed"}', allow="GET, HEAD")

    do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_POST


@contextmanager
def health_server(port):
    """Serve probes independently of potentially long object collection."""
    with ThreadingHTTPServer(("127.0.0.1", port), HealthHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                        name="worker-health", daemon=True)
        thread.start()
        try:
            yield server.server_address
        finally:
            server.shutdown()
            thread.join()


def run_with_health(main, settings=None):
    """Run the CLI with a listener only when an operator configures its port."""
    settings = os.environ if settings is None else settings
    value = settings.get(PORT_ENV)
    if value is None:
        return main()
    try:
        port = int(value)
        if not 1 <= port <= 65535:
            raise ValueError
    except (TypeError, ValueError):
        raise SystemExit("Invalid worker health port (expected 1–65535)") from None
    # Keep worker exceptions and exit codes unchanged; only classify bind errors.
    with ExitStack() as stack:
        try:
            stack.enter_context(health_server(port))
        except OSError:
            raise SystemExit("Worker health listener unavailable") from None
        return main()
