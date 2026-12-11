"""Bounded, credential-free smoke checks for a promoted production deployment."""

import argparse
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

LIMIT = 1024 * 1024
TIMEOUT = 10
ALLOWED_HOSTS = {"testnet-archive-web.vercel.app", "testnet.wooten.link"}
DEPLOYMENT_HOST = re.compile(
    r"testnet-archive-[a-z0-9]+(?:-[a-z0-9]+)*-wooten\.vercel\.app"
)
ASSETS = (
    ("homepage", "/", {"text/html"}, "<title>Stellar Testnet Archive</title>"),
    ("application", "/app.mjs", {"text/javascript", "application/javascript"}, "./manifest.mjs"),
    ("manifest", "/manifest.mjs", {"text/javascript", "application/javascript"}, "export async function capture"),
    ("stylesheet", "/style.css", {"text/css"}, "{"),
    ("catalog", "/archive-catalog.json", {"application/json"},
     ("schema", "stellar-testnet-archive-catalog-v1")),
    ("openapi", "/openapi.json", {"application/json"},
     ("info.title", "Stellar Testnet Archive public API")),
)


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def site_origin(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("deployment URL is required")
    value = value.strip()
    if "://" not in value:
        if value.startswith("//"):
            raise ValueError("deployment URL must be an HTTPS origin")
        value = "https://" + value
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ValueError("invalid deployment URL") from None
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or port is not None
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("deployment URL must be an HTTPS origin without credentials or path")
    host = parsed.hostname.lower()
    if host not in ALLOWED_HOSTS and not DEPLOYMENT_HOST.fullmatch(host):
        raise ValueError("deployment host is not an approved archive production host")
    return "https://" + host


def validate_deployment_sha(value):
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", value):
        raise ValueError("deployment commit must be a full 40-character SHA")
    return value.lower()


def matches_content(path, marker, content):
    if isinstance(marker, tuple):
        document = json.loads(content)
        if not isinstance(document, dict):
            return False
        key, expected = marker
        value = document
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                return False
            value = value[part]
        return value == expected
    return marker in content


def probe(origin, asset, opener):
    name, path, media_types, marker = asset
    url = origin + path
    result = {"name": name, "path": path, "ok": False}
    request = Request(url, headers={"Accept": "*/*"})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            status = getattr(response, "status", getattr(response, "code", None))
            if status != 200:
                raise ValueError(f"HTTP {status}")
            if response.geturl() != url:
                raise ValueError("unexpected redirect")
            content_type = response.headers.get_content_type()
            if content_type not in media_types:
                raise ValueError("unexpected content type")
            if response.headers.get_all("Set-Cookie", []):
                raise ValueError("unexpected Set-Cookie header")
            body = response.read(LIMIT + 1)
            if len(body) > LIMIT:
                raise ValueError("response too large")
            content = body.decode("utf-8")
            if not matches_content(path, marker, content):
                raise ValueError("unexpected response content")
            result.update({"ok": True, "status": status, "content_type": content_type})
    except HTTPError as error:
        result["error"] = f"HTTP {error.code}"
    except (URLError, OSError) as error:
        result["error"] = f"request failed: {type(error).__name__}"
    except (ValueError, UnicodeError) as error:
        result["error"] = str(error)
    return result


def smoke(site, deployment_sha=None, opener=None):
    origin = site_origin(site)
    deployment_sha = validate_deployment_sha(deployment_sha)
    if opener is None:
        opener = build_opener(NoRedirectHandler())
    checks = [probe(origin, asset, opener) for asset in ASSETS]
    return {
        "site": origin,
        "deployment_sha": deployment_sha,
        "ok": all(check["ok"] for check in checks),
        "checks": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", help="Vercel production deployment URL or approved archive origin")
    parser.add_argument("--deployment-sha", help="Full Git SHA promoted by Vercel")
    args = parser.parse_args()
    try:
        report = smoke(args.site, args.deployment_sha)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(not report["ok"])


if __name__ == "__main__":
    raise SystemExit(main())
