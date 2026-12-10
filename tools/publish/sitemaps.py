"""Generate bounded sitemap files from a sorted, published record URL manifest."""

import argparse
import hashlib
from pathlib import Path
import re
import tempfile
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

MAX_COUNT = 50_000
MAX_BYTES = 50 * 1024 * 1024
MAX_URL = 2047
HEADER = b'<?xml version="1.0" encoding="UTF-8"?>\n'
NAMESPACE = b' xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
URL_START = HEADER + b'<urlset' + NAMESPACE
URL_END = b'</urlset>\n'
INDEX_START = HEADER + b'<sitemapindex' + NAMESPACE
INDEX_END = b'</sitemapindex>\n'


def validate_url(url, origin):
    if (not url or len(url) > MAX_URL or not re.fullmatch(r"[!-~]+", url)
            or any(c in url for c in '#\\<>"{}|^`')
            or re.search(r"%(?![0-9a-fA-F]{2})", url)):
        raise ValueError("Invalid canonical sitemap URL")
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or not parsed.path.startswith("/")
            or url != origin + parsed.path + ("?" + parsed.query if parsed.query else "")):
        raise ValueError("Sitemap URL must be an absolute same-origin HTTPS URL")
    return url


def entry(tag, url):
    return f"  <{tag}><loc>{escape(url)}</loc></{tag}>\n".encode("ascii")


def generate(source, output, origin, *, max_count=10_000, max_bytes=10 * 1024 * 1024):
    """Publish a complete new directory or leave the destination untouched.

    The manifest is an authoritative sorted list of actually published record
    pages, not an upstream ledger range or an offline browser reference.
    """
    if (not isinstance(origin, str) or not origin.startswith("https://")
            or not urlsplit(origin).hostname):
        raise ValueError("Expected an HTTPS origin without a path")
    validate_url(origin + "/", origin)
    if urlsplit(origin).netloc != origin[len("https://"):]:
        raise ValueError("Expected an HTTPS origin without a path")
    if not 1 <= max_count <= MAX_COUNT or not len(URL_START) + len(URL_END) < max_bytes <= MAX_BYTES:
        raise ValueError("Invalid sitemap limits")
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary:
        stage = Path(temporary) / "publish"
        stage.mkdir()
        index = bytearray(INDEX_START)
        segment = bytearray(URL_START)
        count = segments = 0

        def flush():
            nonlocal segment, count, segments
            if not count:
                return
            segment.extend(URL_END)
            digest = hashlib.sha256(segment).hexdigest()
            name = f"sitemap-records-{digest}.xml"
            item = entry("sitemap", validate_url(origin + "/" + name, origin))
            if segments >= MAX_COUNT or len(index) + len(item) + len(INDEX_END) > MAX_BYTES:
                raise ValueError("Sitemap index exceeds protocol limits")
            (stage / name).write_bytes(segment)
            index.extend(item)
            segments += 1
            segment = bytearray(URL_START)
            count = 0

        previous = None
        while True:
            # Limit each read even for malformed manifests with enormous lines.
            line = source.readline(MAX_URL + 3)
            if not line:
                break
            url = validate_url(line.removesuffix("\n").removesuffix("\r"), origin)
            if previous is not None and url <= previous:
                raise ValueError("Manifest URLs must be strictly sorted and unique")
            previous = url
            item = entry("url", url)
            if len(URL_START) + len(item) + len(URL_END) > max_bytes:
                raise ValueError("Record URL exceeds segment byte limit")
            if count == max_count or len(segment) + len(item) + len(URL_END) > max_bytes:
                flush()
            segment.extend(item)
            count += 1
        flush()
        if not segments:
            raise ValueError("No published historical record URLs")
        index.extend(INDEX_END)
        (stage / "sitemap.xml").write_bytes(index)
        stage.rename(output)
    return segments


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--urls", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-count", type=int, default=10_000)
    parser.add_argument("--max-bytes", type=int, default=10 * 1024 * 1024)
    args = parser.parse_args()
    with args.urls.open(encoding="ascii", newline="") as source:
        generate(source, args.output, args.origin, max_count=args.max_count,
                 max_bytes=args.max_bytes)


if __name__ == "__main__":
    main()
