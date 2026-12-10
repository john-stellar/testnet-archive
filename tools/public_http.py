"""Public HTTP diagnostics contain only fixed messages and numeric status codes."""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import logging

LOGGER = logging.getLogger("archive.public_http")


class PublicHTTPHandler(BaseHTTPRequestHandler):
    """Do not echo request data or runtime details in protocol errors or logs."""

    def version_string(self):
        return "TestnetArchive"

    def log_request(self, code="-", size="-"):
        if isinstance(code, int) and 100 <= code <= 599:
            LOGGER.info("Public HTTP response status=%d", code)
        else:
            LOGGER.info("Public HTTP response")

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
    def handle_error(self, request, client_address):
        # Keep the default failure/connection lifecycle without printing a
        # traceback, local filesystem paths, or exception arguments.
        LOGGER.error("Public HTTP request failed")
