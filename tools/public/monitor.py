"""Bounded, credential-free probes of public archive service availability."""

import argparse
from datetime import datetime, timezone
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.admin.notifications import notify_admin, resolve_recipient

SITE = "https://testnet-archive-web.vercel.app"
LIMIT = 1024 * 1024
TIMEOUT = 10
API_ENDPOINTS = (
    ("api_discovery", "/api/v1", ("version", "v1")),
    ("api_liveness", "/api/v1/health/live", ("status", "live")),
    ("api_readiness", "/api/v1/health/ready", ("status", "ready")),
)


def api_origin(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.path not in ("", "/")
            or parsed.query or parsed.fragment):
        raise argparse.ArgumentTypeError("API origin must be a public HTTPS origin")
    return value.rstrip("/")


def api_error_rate(value):
    if not math.isfinite(value) or not 0 <= value <= 1:
        raise argparse.ArgumentTypeError("API error rate must be between 0 and 1")
    return value


def targets(api=None):
    result = [
        ("homepage", SITE + "/", "text/html", "<title>Stellar Testnet Archive</title>"),
        ("catalog", SITE + "/archive-catalog.json", "application/json",
         ("schema", "stellar-testnet-archive-catalog-v1")),
        ("openapi", SITE + "/openapi.json", "application/json", ("openapi", None)),
    ]
    if api:
        result.extend((name, api + path, "application/json", marker)
                      for name, path, marker in API_ENDPOINTS)
    return result


def probe(target, threshold, run=subprocess.run):
    name, url, mime, marker = target
    result = {"endpoint": name, "available": False, "status_code": None,
              "response_seconds": None, "slow": False, "error": None}
    try:
        with tempfile.TemporaryDirectory() as directory:
            body = Path(directory) / "response"
            completed = run([
                "curl", "--disable", "--silent", "--show-error", "--proto", "=https",
                "--connect-timeout", "5", "--max-time", str(TIMEOUT),
                "--max-filesize", str(LIMIT), "--output", str(body),
                "--write-out", "%{http_code}\n%{content_type}\n%{time_total}",
                url,
            ], capture_output=True, text=True, timeout=TIMEOUT + 2, check=False)
            if completed.returncode:
                raise ValueError(f"curl exit {completed.returncode}")
            status, content_type, elapsed = completed.stdout.splitlines()
            result["status_code"] = int(status)
            duration = float(elapsed)
            if not math.isfinite(duration) or duration < 0:
                raise ValueError("invalid response duration")
            result["response_seconds"] = duration
            if status != "200":
                raise ValueError(f"HTTP {status}")
            if content_type.split(";", 1)[0].strip().lower() != mime:
                raise ValueError("unexpected content type")
            if body.stat().st_size > LIMIT:
                raise ValueError("response too large")
            content = body.read_text(encoding="utf-8")
            if isinstance(marker, tuple):
                key, expected = marker
                document = json.loads(content)
                if (not isinstance(document, dict) or key not in document
                        or (expected is not None and document[key] != expected)
                        or (expected is None and not isinstance(document[key], str))):
                    raise ValueError("unexpected JSON contract")
            elif marker not in content:
                raise ValueError("unexpected HTML content")
            result["available"] = True
            result["slow"] = duration > threshold
    except subprocess.TimeoutExpired:
        result["error"] = "probe deadline exceeded"
    except (OSError, ValueError) as error:
        # Do not emit response bodies, request headers, or curl diagnostics.
        result["error"] = (str(error) if type(error) is ValueError
                           else "invalid or unreadable response")
    return result


def monitor(api, threshold, check=probe):
    return [check(target, threshold) for target in targets(api)]


def _percentile_ms(values, fraction):
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return round(ordered[rank - 1] * 1000, 3)


def api_metrics(results):
    """Summarize synthetic API probe failures and end-to-end response latency."""
    rows = [row for row in results if row["endpoint"].startswith("api_")]
    latencies = [row["response_seconds"] for row in rows
                 if row["response_seconds"] is not None]
    errors = sum(not row["available"] for row in rows)
    return {
        "configured": bool(rows),
        "probe_count": len(rows),
        "error_count": errors,
        "error_rate": round(errors / len(rows), 4) if rows else None,
        "slow_count": sum(row["slow"] for row in rows),
        "latency_ms": {
            "p50": _percentile_ms(latencies, 0.50),
            "p95": _percentile_ms(latencies, 0.95),
            "max": round(max(latencies) * 1000, 3) if latencies else None,
        },
    }


def notification_alerts(results):
    alerts = []
    for row in results:
        if not row["available"]:
            alerts.append({"kind": "public-endpoint-unavailable",
                           "endpoint": row["endpoint"], "error": row["error"]})
        elif row["slow"]:
            alerts.append({"kind": "public-endpoint-slow",
                           "endpoint": row["endpoint"],
                           "response_seconds": row["response_seconds"]})
    return alerts

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api-origin", type=api_origin)
    parser.add_argument("--slow-seconds", type=float, default=3)
    parser.add_argument("--max-api-error-rate", type=api_error_rate, default=0.0)
    parser.add_argument("--recipient", help="Administrator mailbox; overrides ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    parser.add_argument("--notification-state", type=Path,
                        help="Private persistent deduplication state (defaults to the user state directory)")
    args = parser.parse_args(argv)
    try:
        recipient = resolve_recipient(args.recipient)
    except ValueError as exc:
        parser.error(str(exc))
    if not math.isfinite(args.slow_seconds) or not 0 < args.slow_seconds <= TIMEOUT:
        parser.error("slow-seconds must be positive and at most 10")
    results = monitor(args.api_origin, args.slow_seconds)
    metrics = api_metrics(results)
    report = {
        "sampled_at_utc": datetime.now(timezone.utc).isoformat(),
        "api_configured": args.api_origin is not None,
        "slow_seconds": args.slow_seconds,
        "max_api_error_rate": args.max_api_error_rate,
        "api_metrics": metrics,
        "probes": results,
    }
    print(json.dumps(report, indent=2))
    alerts = notification_alerts(results)
    try:
        notify_admin("public-service", alerts, recipient=recipient,
                     state_path=args.notification_state,
                     identity_fields=("kind", "endpoint"))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print("ALERT: administrator notification failed: " + type(exc).__name__, file=sys.stderr)
        return 2
    static_failures = any(not row["available"] or row["slow"] for row in results
                          if not row["endpoint"].startswith("api_"))
    api_slow = metrics["slow_count"] > 0
    api_errors = (metrics["error_rate"] is not None
                  and metrics["error_rate"] > args.max_api_error_rate)
    return int(static_failures or api_slow or api_errors)


if __name__ == "__main__":
    raise SystemExit(main())
