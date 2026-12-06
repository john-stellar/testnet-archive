"""Offline HTTP and lifecycle tests for the optional worker health listener."""

from contextlib import contextmanager
import http.client
import json
import socket
import unittest
from unittest.mock import patch

from tools.worker_health import PORT_ENV, health_server, run_with_health


class WorkerHealthTest(unittest.TestCase):
    def request(self, address, method="GET", path="/healthz"):
        connection = http.client.HTTPConnection(*address, timeout=3)
        try:
            connection.request(method, path)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_http_contract_and_shutdown(self):
        with health_server(0) as address:
            self.assertEqual(address[0], "127.0.0.1")
            status, headers, body = self.request(address)
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), {"status": "ok"})
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertEqual(headers["Content-Type"], "application/json")
            self.assertEqual(int(headers["Content-Length"]), len(body))
            self.assertEqual(self.request(address, "HEAD")[2], b"")
            self.assertEqual(self.request(address, path="/healthz?x=1")[0], 404)
            self.assertEqual(self.request(address, path="/unknown")[0], 404)
            status, headers, _ = self.request(address, "POST")
            self.assertEqual(status, 405)
            self.assertEqual(headers["Allow"], "GET, HEAD")
        with self.assertRaises(OSError):
            self.request(address)

    def test_opt_in_validation_and_worker_exit(self):
        self.assertEqual(run_with_health(lambda: 7, {}), 7)
        for value in ("", "abc", "0", "65536", "-1"):
            with self.subTest(value=value), self.assertRaises(SystemExit):
                run_with_health(self.fail, {PORT_ENV: value})
        with patch("tools.worker_health.health_server") as server:
            self.assertEqual(run_with_health(lambda: 9, {PORT_ENV: "8765"}), 9)
            server.assert_called_once_with(8765)
            server.return_value.__exit__.assert_called_once()

    def test_listener_available_during_worker(self):
        addresses = []

        @contextmanager
        def ephemeral(port):
            self.assertEqual(port, 8765)
            with health_server(0) as address:
                addresses.append(address)
                yield address

        def work():
            self.assertEqual(self.request(addresses[0])[0], 200)
            return 4

        with patch("tools.worker_health.health_server", side_effect=ephemeral):
            self.assertEqual(run_with_health(work, {PORT_ENV: "8765"}), 4)
        with self.assertRaises(OSError):
            self.request(addresses[0])

    def test_bind_failure_does_not_start_worker(self):
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            occupied.listen()
            with self.assertRaisesRegex(SystemExit, "listener unavailable"):
                run_with_health(self.fail, {PORT_ENV: str(occupied.getsockname()[1])})

    def test_worker_error_propagates_and_listener_closes(self):
        with patch("tools.worker_health.health_server", wraps=health_server) as server:
            def fail():
                raise OSError("worker failure")

            # Use an ephemeral listener without a racy free-port discovery.
            server.side_effect = lambda port: health_server(0)
            with self.assertRaisesRegex(OSError, "worker failure"):
                run_with_health(fail, {PORT_ENV: "8765"})
            server.assert_called_once_with(8765)


if __name__ == "__main__":
    unittest.main()
