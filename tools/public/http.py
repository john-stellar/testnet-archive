"""Public HTTP diagnostics contain only fixed messages and numeric status codes."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging
from time import monotonic

LOGGER = logging.getLogger("archive.public_http")


class PublicHTTPHandler(BaseHTTPRequestHandler):
    """Do not echo request data or runtime details in protocol errors or logs."""

    def version_string(self):
        return "TestnetArchive"

    def handle_one_request(self):
        started = monotonic()
        self._public_response_status = None
        completed = True
        try:
            return super().handle_one_request()
        except Exception:
            completed = False
            raise
        finally:
            status = self._public_response_status
            if status is None and not completed:
                status = 500
            if isinstance(status, int) and 100 <= status <= 599:
                LOGGER.info(
                    "Public HTTP request status=%d latency_ms=%.3f completed=%s",
                    status, max(0.0, (monotonic() - started) * 1000),
                    str(completed).lower(),
                )

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and 100 <= code <= 599:
            self._public_response_status = code

    def log_message(self, format, *args):
        # The standard library may supply the full request line or exception.
        # Even malformed requests must not introduce arbitrary log text.
        LOGGER.warning("Public HTTP diagnostic")

    def send_error(self, code, message=None, explain=None):
        try:
            phrase = HTTPStatus(code).phrase
        except ValueError:
            phrase = "HTTP error"
        super().send_error(code, message=phrase,
                           explain="Request could not be completed.")


class PublicHTTPServer(ThreadingHTTPServer):
    def __init__(self, *args, **kwargs):
        LOGGER.setLevel(logging.INFO)
        if not logging.getLogger().handlers:
            logging.basicConfig(level=logging.INFO)
        super().__init__(*args, **kwargs)

    def handle_error(self, request, client_address):
        # Keep the default failure/connection lifecycle without printing a
        # traceback, local filesystem paths, or exception arguments.
        LOGGER.error("Public HTTP request failed")
