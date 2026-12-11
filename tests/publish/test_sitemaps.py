import io
from pathlib import Path
import tempfile
import unittest
from xml.etree import ElementTree as ET

from tools.publish.sitemaps import generate, URL_START, URL_END, entry

ORIGIN = "https://archive.example"
NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
URLS = [ORIGIN + "/records/2025-01-01/2?kind=ledger&v=1",
        ORIGIN + "/records/2025-01-01/3",
        ORIGIN + "/records/2025-02-01/2"]


class SitemapTests(unittest.TestCase):
    def test_segments_and_index(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "first"
            source = "\n".join(URLS)
            self.assertEqual(generate(io.StringIO(source), output, ORIGIN, max_count=2), 2)
            index = ET.parse(output / "sitemap.xml").getroot()
            self.assertEqual(index.tag, NS + "sitemapindex")
            found = []
            for loc in index.findall(f"{NS}sitemap/{NS}loc"):
                segment = output / loc.text.rsplit("/", 1)[1]
                root = ET.parse(segment).getroot()
                self.assertEqual(root.tag, NS + "urlset")
                urls = root.findall(f"{NS}url/{NS}loc")
                self.assertLessEqual(len(urls), 2)
                found.extend(item.text for item in urls)
            self.assertEqual(found, URLS)
            second = Path(directory) / "second"
            generate(io.StringIO(source), second, ORIGIN, max_count=2)
            self.assertEqual({p.name: p.read_bytes() for p in output.iterdir()},
                             {p.name: p.read_bytes() for p in second.iterdir()})

    def test_byte_bound(self):
        limit = len(URL_START) + len(URL_END) + max(len(entry("url", u)) for u in URLS)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "sitemaps"
            self.assertEqual(generate(io.StringIO("\n".join(URLS)), output, ORIGIN,
                                      max_bytes=limit), 3)
            self.assertTrue(all(p.stat().st_size <= limit
                                for p in output.glob("sitemap-records-*.xml")))

    def test_rejects_bad_manifest_without_publication(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "sitemaps"
            for invalid in ("", URLS[0] + "#reset=2025-01-01",
                            "https://other.example/record", "http://archive.example/record",
                            URLS[0] + "\n" + URLS[0], "\n".join(reversed(URLS)),
                            ORIGIN + "/" + "x" * 5000, ORIGIN + "/bad%ZZ"):
                with self.subTest(invalid=invalid[:100]), self.assertRaises(ValueError):
                    generate(io.StringIO(invalid), output, ORIGIN)
                self.assertFalse(output.exists())
            with self.assertRaises(ValueError):
                generate(io.StringIO(URLS[0]), output, ORIGIN, max_bytes=150)
            self.assertFalse(output.exists())
            generate(io.StringIO(URLS[0]), output, ORIGIN)
            original = (output / "sitemap.xml").read_bytes()
            with self.assertRaises(FileExistsError):
                generate(io.StringIO(URLS[1]), output, ORIGIN)
            self.assertEqual((output / "sitemap.xml").read_bytes(), original)
