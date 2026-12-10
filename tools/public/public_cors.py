"""Credential-free CORS for public read-only HTTP services, never admin routes."""

from urllib.parse import urlsplit


def public_route(target, *, exact=(), prefixes=()):
    """Match only explicitly published route namespaces, without querying storage."""
    if not target.startswith("/") or target.startswith("//"):
        return False
    try:
        url = urlsplit(target)
    except ValueError:
        return False
    return (not url.scheme and not url.netloc and not url.fragment
            and (url.path in exact or url.path.startswith(prefixes)))


class PublicCors:
    """Mixin for handlers whose published responses contain only public data."""

    def cors_route(self):
        raise NotImplementedError

    def admit_preflight(self):
        return True

    def end_headers(self):
        if self.command in ("GET", "HEAD") and self.cors_route():
            # A fixed wildcard permits public, noncredentialed reads without
            # reflecting untrusted origins or varying caches by origin.
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Expose-Headers",
                             "ETag, Accept-Ranges, Content-Range, Content-Disposition")
        super().end_headers()

    def do_OPTIONS(self):
        # Preflight is a transport negotiation, not a read or a write. Never
        # dispatch it to a database, publication catalog, or upstream service.
        origins = self.headers.get_all("Origin", [])
        methods = self.headers.get_all("Access-Control-Request-Method", [])
        requested = self.headers.get_all("Access-Control-Request-Headers", [])
        allowed_headers = {name.strip().lower() for value in requested
                           for name in value.split(",")}
        if (not self.cors_route() or len(origins) != 1 or not origins[0].strip()
                or len(methods) != 1 or methods[0] not in ("GET", "HEAD")
                or not allowed_headers <= {"range"}):
            return self.reject_write()

        if not self.admit_preflight():
            return
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD")
        self.send_header("Access-Control-Allow-Headers", "Range")
        self.send_header("Vary", "Origin, Access-Control-Request-Method, Access-Control-Request-Headers")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
