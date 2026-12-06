"""Offline regression tests for retry eligibility and terminal validation failures."""

import errno
import http.client
import socket
import ssl
import sys
import unittest
import urllib.error
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from datalake_discovery import InterruptedDownload, is_transient_failure, retry


class FailureClassificationTests(unittest.TestCase):
    def test_retryable_transport_errors(self):
        for failure in (
            TimeoutError(), ConnectionResetError(), InterruptedDownload(),
            http.client.IncompleteRead(b""), socket.gaierror(socket.EAI_AGAIN, "temporary"),
            urllib.error.URLError(TimeoutError()),
            urllib.error.URLError(OSError(errno.ENETUNREACH, "network")),
            urllib.error.HTTPError("https://example.invalid", 503, "", {}, None),
        ):
            with self.subTest(failure=failure):
                self.assertTrue(is_transient_failure(failure))
                calls, waits = [], []

                def operation():
                    calls.append(1)
                    if len(calls) == 1:
                        raise failure
                    return "ok"

                self.assertEqual(retry(operation, sleep=waits.append), "ok")
                self.assertEqual(len(calls), 2)
                self.assertEqual(len(waits), 1)

    def test_terminal_errors_are_not_retried(self):
        for failure in (
            ValueError("invalid XDR"), ValueError("digest mismatch"), ET.ParseError(),
            UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid"),
            PermissionError(), FileNotFoundError(), OSError(errno.ENOSPC, "disk full"),
            ssl.SSLError("certificate"),
            urllib.error.URLError(ssl.SSLError("certificate")),
            urllib.error.URLError(socket.gaierror(socket.EAI_NONAME, "unknown host")),
            urllib.error.URLError("unsupported URL"),
            urllib.error.HTTPError("https://example.invalid", 404, "", {}, None),
        ):
            with self.subTest(failure=failure):
                self.assertFalse(is_transient_failure(failure))
                calls, waits = [], []

                def operation():
                    calls.append(1)
                    raise failure

                with self.assertRaises(type(failure)) as caught:
                    retry(operation, sleep=waits.append)
                self.assertIs(caught.exception, failure)
                self.assertEqual(calls, [1])
                self.assertEqual(waits, [])


if __name__ == "__main__":
    unittest.main()
