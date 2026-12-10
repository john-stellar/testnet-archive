"""Network-free regression tests for resilient public inventory requests."""
import io
import ssl
import unittest
import urllib.error
import urllib.parse
from email.utils import formatdate
from unittest.mock import patch

from tests.test_inventory import RESET, batch, listing, archive


class Response(io.BytesIO):
    def __init__(self, body, headers=None, status=200):
        super().__init__(body)
        self.headers = headers or {}
        self.status = status


def error(code, headers=None):
    return urllib.error.HTTPError(archive.BUCKET, code, "test response", headers or {}, None)


class ListingTransportTest(unittest.TestCase):
    def test_timeout_and_rate_limit_retry_same_page(self):
        first = listing(objects=[(RESET, batch(2, 3), 10)], token="opaque+/=").getvalue()
        second = listing(objects=[(RESET, batch(4, 5), 20)]).getvalue()
        outcomes = iter([Response(first), TimeoutError("socket timed out"),
                         error(429, {"Retry-After": "7"}),
                         Response(second, {"Content-Length": str(len(second))})])
        calls, waits = [], []

        def opener(url):
            calls.append(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query))
            outcome = next(outcomes)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with patch.object(archive.random, "random", return_value=0):
            result = archive.inventory(RESET, opener=opener, sleep=waits.append, attempts=3)
        self.assertEqual(result["resets"][RESET]["batch_count"], 2)
        self.assertEqual(result["resets"][RESET]["size_bytes"], 30)
        self.assertEqual(waits, [1, 7])
        self.assertNotIn("continuation-token", calls[0])
        self.assertEqual(calls[1:], [calls[1]] * 3)
        self.assertEqual(calls[1]["continuation-token"], ["opaque+/="])

    def test_retry_after_http_date_and_excessive_delay(self):
        now = 1_700_000_000
        for header, expected in [(formatdate(now + 12, usegmt=True), 12),
                                 (formatdate(now - 10, usegmt=True), 0), ("0008", 8)]:
            with self.subTest(header=header):
                waits = []
                outcomes = iter([error(503, {"Retry-After": header}), "ok"])

                def operation():
                    result = next(outcomes)
                    if isinstance(result, Exception):
                        raise result
                    return result

                self.assertEqual(archive.retry(operation, sleep=waits.append, clock=lambda: now), "ok")
                self.assertEqual(waits, [expected])

        for header in ("61", "999999999999999999999", formatdate(now + 61, usegmt=True)):
            with self.subTest(header=header):
                waits, calls = [], []

                def operation():
                    calls.append(1)
                    raise error(429, {"Retry-After": header})

                with self.assertRaises(urllib.error.HTTPError):
                    archive.retry(operation, sleep=waits.append, clock=lambda: now)
                self.assertEqual(calls, [1])
                self.assertEqual(waits, [])

    def test_exhaustion_does_not_return_partial_inventory(self):
        calls, waits = [], []
        first = listing(token="next").getvalue()

        def opener(url):
            calls.append(url)
            if len(calls) == 1:
                return Response(first)
            raise error(503, {"Retry-After": "invalid"})

        with patch.object(archive.random, "random", return_value=0):
            with self.assertRaises(urllib.error.HTTPError):
                archive.inventory(RESET, opener=opener, attempts=3, sleep=waits.append)
        self.assertEqual(len(calls), 4)
        self.assertEqual(calls[1:], [calls[1]] * 3)
        self.assertEqual(waits, [1, 2])

    def test_incomplete_listing_retries_and_invalid_response_fails(self):
        body = listing(objects=[(RESET, batch(2, 3), 10)]).getvalue()
        # Even syntactically valid XML is not complete if the body is short.
        outcomes = iter([Response(body, {"Content-Length": str(len(body) + 1)}),
                         Response(body, {"Content-Length": str(len(body))})])
        waits = []
        self.assertEqual(len(archive.list_page(RESET, opener=lambda url: next(outcomes),
                                               sleep=waits.append)["entries"]), 1)
        self.assertEqual(len(waits), 1)
        for response in (Response(body, status=206),
                         Response(body, {"Content-Range": "bytes 0-1/2"}),
                         Response(body, {"Content-Encoding": "gzip"}),
                         Response(body, {"Content-Length": "1"})):
            waits = []
            with self.assertRaises(ValueError):
                archive.list_page(RESET, opener=lambda url: response, sleep=waits.append)
            self.assertEqual(waits, [])

    def test_permanent_and_tls_failures_do_not_retry(self):
        for failure in (error(403), urllib.error.URLError(ssl.SSLError("certificate"))):
            waits = []
            def opener(url):
                raise failure
            with self.assertRaises(type(failure)):
                archive.list_page(RESET, opener=opener, sleep=waits.append)
            self.assertEqual(waits, [])

    def test_request_uses_explicit_socket_timeout(self):
        with patch.object(archive.urllib.request, "build_opener") as build:
            archive.request(archive.BUCKET)
            build.return_value.open.assert_called_once()
            self.assertEqual(build.return_value.open.call_args.kwargs["timeout"], 60)


if __name__ == "__main__":
    unittest.main()
