"""Exercise the real static release origin with synthetic published bytes."""

from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "deploy/public-origin/nginx.conf"
KEY = "/2025-06-18/FFFFFFFD--2-3.xdr.zst"
DATA = b"synthetic compressed artifact"


@unittest.skipUnless(shutil.which("nginx"), "nginx not installed")
class PublicOriginTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        releases = directory / "releases"
        target = releases / KEY.lstrip("/")
        target.parent.mkdir(parents=True)
        target.write_bytes(DATA)
        (releases / "manifest.json").write_text("not an artifact")
        (target.parent / "FFFFFFFC--3.xdr.zst").symlink_to(target)
        with closing(socket.socket()) as listener:
            listener.bind(("127.0.0.1", 0))
            self.port = listener.getsockname()[1]
        config = directory / "nginx.conf"
        config.write_text(CONFIG.read_text().replace(
            "/run/testnet-archive-origin/nginx.pid", str(directory / "nginx.pid")
        ).replace("/srv/testnet-archive/public-releases", str(releases)).replace(
            "127.0.0.1:8080", f"127.0.0.1:{self.port}"
        ).replace("worker_processes auto;", "worker_processes 1;").replace(
            "http {", "http {\n    client_body_temp_path " + str(directory / "body") + ";\n"
            "    proxy_temp_path " + str(directory / "proxy") + ";\n"
            "    fastcgi_temp_path " + str(directory / "fastcgi") + ";\n"
            "    uwsgi_temp_path " + str(directory / "uwsgi") + ";\n"
            "    scgi_temp_path " + str(directory / "scgi") + ";"
        ))
        directory.chmod(0o755)
        command = ["nginx", "-p", str(directory), "-c", str(config)]
        subprocess.run(command + ["-t"], check=True, capture_output=True)
        process = subprocess.Popen(command + ["-g", "daemon off;"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop, process)
        for _ in range(100):
            if process.poll() is not None:
                self.fail("nginx exited before serving")
            try:
                self.request()
                break
            except OSError:
                time.sleep(0.02)
        else:
            self.fail("nginx did not start")

    @staticmethod
    def stop(process):
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def request(self, path=KEY, method="GET", headers=None):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=3)) as conn:
            conn.request(method, path, headers=headers or {})
            res = conn.getresponse()
            return res.status, res.read(), dict(res.getheaders())

    def test_delivery_and_revalidation(self):
        status, body, headers = self.request(headers={"Accept-Encoding": "gzip"})
        self.assertEqual((status, body), (200, DATA))
        self.assertEqual(headers["Content-Type"], "application/zstd")
        self.assertEqual(headers["Content-Length"], str(len(DATA)))
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertNotIn("Content-Encoding", headers)
        self.assertIn("max-age=300", headers["Cache-Control"])
        self.assertIn("no-transform", headers["Cache-Control"])
        self.assertEqual(self.request(method="HEAD")[:2], (200, b""))
        status, body, cached = self.request(headers={"If-None-Match": headers["ETag"]})
        self.assertEqual((status, body), (304, b""))
        self.assertEqual(cached["Cache-Control"], headers["Cache-Control"])
        status, body, partial = self.request(headers={"Range": "bytes=2-5"})
        self.assertEqual((status, body), (206, DATA[2:6]))
        self.assertEqual(partial["Content-Range"], f"bytes 2-5/{len(DATA)}")
        self.assertEqual(partial["Cache-Control"], "no-store")

    def test_errors_are_not_cached(self):
        for path in ("/", "/manifest.json", "/2025-06-18/",
                     "/2025-06-18/FFFFFFFC--3.xdr.zst",
                     "/2025-06-18/FFFFFFFB--4.xdr.zst"):
            with self.subTest(path=path):
                status, _, headers = self.request(path)
                self.assertEqual(status, 404)
                self.assertEqual(headers["Cache-Control"], "no-store")
        for method in ("POST", "PUT", "DELETE"):
            status, _, headers = self.request(method=method)
            self.assertEqual(status, 403)
            self.assertEqual(headers["Cache-Control"], "no-store")
        status, _, headers = self.request(headers={"Range": "bytes=999-"})
        self.assertEqual(status, 416)
        self.assertEqual(headers["Cache-Control"], "no-store")


if __name__ == "__main__":
    unittest.main()
