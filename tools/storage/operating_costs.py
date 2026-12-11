#!/usr/bin/env python3
"""Monitor import-worker payload/CPU usage and normalized provider billing exports."""

from pathlib import Path as _ToolPath
import sys as _tool_sys
_tool_sys.path.insert(0, str(_ToolPath(__file__).resolve().parents[2]))
import tools as _tools  # Configure grouped tool imports.

import argparse
from datetime import datetime, timezone
from fractions import Fraction
import json
import math
from pathlib import Path
import re
import sqlite3
import sys

from import_jobs import JobStore

UNITS = {"GB": 10**9, "GiB": 2**30}
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")
MAX_INTEGER = 2**63 - 1
REPORT_SCHEMA = "stellar-testnet-provider-usage-v1"
METRICS_SCHEMA = "stellar-testnet-job-metrics-v1"


def utc_datetime(value, label):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid " + label)
    if not (value.endswith("Z") or value.endswith("+00:00")):
        raise ValueError(label + " must use UTC")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid " + label) from exc
    if parsed.tzinfo is None or parsed.utcoffset().total_seconds() != 0:
        raise ValueError(label + " must use UTC")
    return parsed.astimezone(timezone.utc)


def amount(value, label):
    if not isinstance(value, str) or len(value) > 32 or not DECIMAL.fullmatch(value):
        raise ValueError(label + " must be a finite nonnegative decimal string")
    return Fraction(value)


def integer(value, label):
    if type(value) is not int or not 0 <= value <= MAX_INTEGER:
        raise ValueError("invalid " + label)
    return value


def nonnegative_number(value, label, *, optional=False):
    if value is None and optional:
        return None
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError("invalid " + label)
    return float(value)


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError("non-finite JSON number")


def parse_provider_report(document):
    """Validate a normalized, credential-free provider usage snapshot."""
    expected = {
        "schema", "currency", "observed_at_utc", "period_start_utc",
        "period_end_utc", "services",
    }
    if not isinstance(document, dict) or set(document) != expected:
        raise ValueError("invalid provider report fields")
    if document["schema"] != REPORT_SCHEMA or document["currency"] != "USD":
        raise ValueError("unsupported provider report schema or currency")
    observed = utc_datetime(document["observed_at_utc"], "observed_at_utc")
    start = utc_datetime(document["period_start_utc"], "period_start_utc")
    end = utc_datetime(document["period_end_utc"], "period_end_utc")
    if start >= end:
        raise ValueError("provider report period is empty or reversed")
    services = document["services"]
    if not isinstance(services, list) or not services:
        raise ValueError("provider report must contain at least one service")
    normalized, seen = [], set()
    for row in services:
        fields = {"provider", "service", "network_in_bytes", "network_out_bytes", "cost_usd"}
        if not isinstance(row, dict) or set(row) != fields:
            raise ValueError("invalid provider service fields")
        provider, service = row["provider"], row["service"]
        if (not isinstance(provider, str) or not provider.strip() or len(provider) > 128
                or not isinstance(service, str) or not service.strip() or len(service) > 128):
            raise ValueError("invalid provider or service name")
        identity = (provider.casefold(), service.casefold())
        if identity in seen:
            raise ValueError("duplicate provider service")
        seen.add(identity)
        inbound = row["network_in_bytes"]
        outbound = row["network_out_bytes"]
        if inbound is not None:
            inbound = integer(inbound, "network_in_bytes")
        if outbound is not None:
            outbound = integer(outbound, "network_out_bytes")
        cost = row["cost_usd"]
        if cost is not None:
            amount(cost, "cost_usd")
        normalized.append({
            "provider": provider.strip(),
            "service": service.strip(),
            "network_in_bytes": inbound,
            "network_out_bytes": outbound,
            "cost_usd": cost,
        })
    return {
        "observed_at_utc": observed,
        "period_start_utc": start,
        "period_end_utc": end,
        "services": normalized,
    }


def load_provider_report(path):
    with Path(path).open(encoding="utf-8") as stream:
        document = json.load(
            stream, object_pairs_hook=unique_fields, parse_constant=invalid_constant
        )
    return parse_provider_report(document)


def _ceil(value, places=2):
    scale = 10 ** places
    scaled = value * scale
    whole = -(-scaled.numerator // scaled.denominator)
    return f"{whole // scale}.{whole % scale:0{places}d}"


def _sum_bytes(services, field):
    values = [row[field] for row in services]
    known = sum(value for value in values if value is not None)
    complete = all(value is not None for value in values)
    return (known if complete else None), known, complete


def aggregate_provider_usage(report):
    if report is None:
        return ({
            "available": False,
            "service_count": 0,
            "network_in_bytes": None,
            "known_network_in_bytes": 0,
            "network_in_complete": False,
            "network_out_bytes": None,
            "known_network_out_bytes": 0,
            "network_out_complete": False,
            "reported_cost_usd": None,
            "known_reported_cost_usd": None,
            "cost_complete": False,
            "services": [],
        }, None, None)

    services = report["services"]
    inbound, known_inbound, inbound_complete = _sum_bytes(services, "network_in_bytes")
    outbound, known_outbound, outbound_complete = _sum_bytes(services, "network_out_bytes")
    costs = [None if row["cost_usd"] is None else amount(row["cost_usd"], "cost_usd")
             for row in services]
    known_cost = sum((value for value in costs if value is not None), Fraction())
    cost_complete = all(value is not None for value in costs)
    total_cost = known_cost if cost_complete else None
    return ({
        "available": True,
        "observed_at_utc": report["observed_at_utc"].isoformat().replace("+00:00", "Z"),
        "service_count": len(services),
        "network_in_bytes": inbound,
        "known_network_in_bytes": known_inbound,
        "network_in_complete": inbound_complete,
        "network_out_bytes": outbound,
        "known_network_out_bytes": known_outbound,
        "network_out_complete": outbound_complete,
        "reported_cost_usd": None if total_cost is None else _ceil(total_cost),
        "known_reported_cost_usd": _ceil(known_cost),
        "cost_complete": cost_complete,
        "services": services,
    }, total_cost, outbound)


def load_worker_usage(database, period_start, period_end):
    """Aggregate durable per-claim snapshots from the local worker queue."""
    rows = JobStore(database).metrics_history(period_start.isoformat(), period_end.isoformat())
    if rows is None:
        return {
            "available": False,
            "reason": "claim-history-unavailable",
            "claim_count": 0,
            "network_payload_bytes": None,
            "known_network_payload_bytes": 0,
            "network_incomplete_claims": 0,
            "collector_cpu_seconds": None,
            "coordinator_cpu_seconds": None,
            "worker_cpu_seconds": None,
            "cpu_incomplete_claims": 0,
        }

    network, collector_cpu, coordinator_cpu = [], [], []
    for row in rows:
        if not isinstance(row, dict) or row.get("schema") != METRICS_SCHEMA:
            raise ValueError("invalid worker claim metrics")
        received = row.get("received_payload_bytes")
        if received is not None:
            received = integer(received, "received_payload_bytes")
        child_cpu = nonnegative_number(
            row.get("child_cpu_seconds"), "child_cpu_seconds", optional=True
        )
        thread_cpu = nonnegative_number(
            row.get("thread_cpu_seconds"), "thread_cpu_seconds", optional=True
        )
        network.append(received)
        collector_cpu.append(child_cpu)
        coordinator_cpu.append(thread_cpu)

    known_network = sum(value for value in network if value is not None)
    network_complete = all(value is not None for value in network)
    known_collector = sum(value for value in collector_cpu if value is not None)
    known_coordinator = sum(value for value in coordinator_cpu if value is not None)
    collector_complete = all(value is not None for value in collector_cpu)
    coordinator_complete = all(value is not None for value in coordinator_cpu)
    cpu_complete = collector_complete and coordinator_complete
    return {
        "available": True,
        "claim_count": len(rows),
        "network_payload_bytes": known_network if network_complete else None,
        "known_network_payload_bytes": known_network,
        "network_incomplete_claims": sum(value is None for value in network),
        "collector_cpu_seconds": known_collector if collector_complete else None,
        "coordinator_cpu_seconds": known_coordinator if coordinator_complete else None,
        "worker_cpu_seconds": (known_collector + known_coordinator
                               if cpu_complete else None),
        "cpu_incomplete_claims": sum(
            child is None or thread is None
            for child, thread in zip(collector_cpu, coordinator_cpu)
        ),
    }


def _threshold_alert(alerts, kind, observed, limit, warning_percent):
    if observed is None:
        return "unknown"
    if observed >= limit:
        alerts.append({"kind": kind, "severity": "critical"})
        return "critical"
    if observed * 100 >= limit * warning_percent:
        alerts.append({"kind": kind, "severity": "warning"})
        return "warning"
    return "within-limit"


def assess(period_start, period_end, *, provider_report=None, worker_usage=None,
           budget_usd=None, max_network_egress_bytes=None, warning_percent=80,
           unit="GB", worker_transfer_rate=None, worker_compute_rate=None):
    if unit not in UNITS:
        raise ValueError("invalid billing unit")
    if type(warning_percent) is not int or not 1 <= warning_percent <= 100:
        raise ValueError("warning_percent must be from 1 to 100")
    budget = None if budget_usd is None else amount(budget_usd, "budget_usd")
    if max_network_egress_bytes is not None:
        max_network_egress_bytes = integer(max_network_egress_bytes, "max_network_egress_bytes")
    transfer_rate = (None if worker_transfer_rate is None else
                     amount(worker_transfer_rate, "worker_transfer_rate"))
    compute_rate = (None if worker_compute_rate is None else
                    amount(worker_compute_rate, "worker_compute_rate"))

    provider_summary, actual_cost, actual_egress = aggregate_provider_usage(provider_report)
    worker = worker_usage or {
        "available": False,
        "reason": "worker-database-not-configured",
        "claim_count": 0,
        "network_payload_bytes": None,
        "known_network_payload_bytes": 0,
        "network_incomplete_claims": 0,
        "collector_cpu_seconds": None,
        "coordinator_cpu_seconds": None,
        "worker_cpu_seconds": None,
        "cpu_incomplete_claims": 0,
    }

    alerts = []
    unknown_thresholds = []
    budget_status = "not-configured"
    if budget is not None:
        budget_status = _threshold_alert(
            alerts, "reported-operating-cost", actual_cost, budget, warning_percent
        )
        if actual_cost is None:
            unknown_thresholds.append("reported-operating-cost")
    egress_status = "not-configured"
    if max_network_egress_bytes is not None:
        egress_status = _threshold_alert(
            alerts, "reported-network-egress", actual_egress,
            max_network_egress_bytes, warning_percent
        )
        if actual_egress is None:
            unknown_thresholds.append("reported-network-egress")

    transfer_estimate = None
    if (worker.get("available") and worker.get("network_payload_bytes") is not None
            and transfer_rate is not None):
        transfer_estimate = _ceil(
            Fraction(worker["network_payload_bytes"], UNITS[unit]) * transfer_rate
        )
    compute_estimate = None
    if (worker.get("available") and worker.get("worker_cpu_seconds") is not None
            and compute_rate is not None):
        compute_estimate = _ceil(
            Fraction(str(worker["worker_cpu_seconds"])) / 3600 * compute_rate
        )
    if transfer_rate is not None and transfer_estimate is None:
        unknown_thresholds.append("worker-transfer-estimate")
    if compute_rate is not None and compute_estimate is None:
        unknown_thresholds.append("worker-compute-estimate")

    return {
        "schema": "stellar-testnet-operating-costs-v1",
        "currency": "USD",
        "period_start_utc": period_start.isoformat().replace("+00:00", "Z"),
        "period_end_utc": period_end.isoformat().replace("+00:00", "Z"),
        "provider_usage": provider_summary,
        "worker_usage": worker,
        "worker_estimates": {
            "billing_unit": unit,
            "bytes_per_unit": UNITS[unit],
            "transfer_usd": transfer_estimate,
            "compute_usd": compute_estimate,
            "scope": (
                "Worker estimates price only measured import response payload and CPU time. "
                "They exclude transport overhead, host idle time, database/API/frontend compute, "
                "public egress, storage, requests, tax, and provider minimums."
            ),
        },
        "budget": {
            "limit_usd": None if budget is None else _ceil(budget),
            "reported_spend_usd": provider_summary["reported_cost_usd"],
            "status": budget_status,
        },
        "network_egress": {
            "limit_bytes": max_network_egress_bytes,
            "reported_bytes": provider_summary["network_out_bytes"],
            "status": egress_status,
        },
        "warning_percent": warning_percent,
        "unknown_thresholds": sorted(unknown_thresholds),
        "alerts": alerts,
        "scope": (
            "Provider totals are actual only to the extent the normalized export is complete. "
            "Null provider fields remain unknown, never zero. Provider costs and worker estimates "
            "are separate and must not be added when the provider bill already includes them. "
            "No billing API, provider account, or credential is accessed."
        ),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path,
                        help="Persistent import-jobs SQLite database")
    parser.add_argument("--provider-report", type=Path,
                        help="Normalized provider usage JSON export")
    parser.add_argument("--period-start", help="UTC ISO-8601 start, inclusive")
    parser.add_argument("--period-end", help="UTC ISO-8601 end, exclusive")
    parser.add_argument("--budget-usd", help="Provider spend limit for the report period")
    parser.add_argument("--max-network-egress-bytes", type=int)
    parser.add_argument("--warning-percent", type=int, default=80)
    parser.add_argument("--worker-transfer-usd-per-unit")
    parser.add_argument("--worker-compute-usd-per-hour")
    parser.add_argument("--unit", choices=tuple(UNITS), default="GB")
    args = parser.parse_args(argv)

    if not args.database and not args.provider_report:
        parser.error("configure --database, --provider-report, or both")
    if (args.period_start is None) != (args.period_end is None):
        parser.error("--period-start and --period-end must be supplied together")
    if args.provider_report is None and (
            args.budget_usd is not None or args.max_network_egress_bytes is not None):
        parser.error("provider thresholds require --provider-report")
    if args.database is None and (
            args.worker_transfer_usd_per_unit is not None
            or args.worker_compute_usd_per_hour is not None):
        parser.error("worker rates require --database")

    try:
        provider_report = (load_provider_report(args.provider_report)
                          if args.provider_report is not None else None)
        if provider_report is not None:
            start = provider_report["period_start_utc"]
            end = provider_report["period_end_utc"]
            if args.period_start is not None:
                requested_start = utc_datetime(args.period_start, "period_start")
                requested_end = utc_datetime(args.period_end, "period_end")
                if requested_start != start or requested_end != end:
                    raise ValueError("requested period does not match provider report")
        else:
            if args.period_start is None:
                parser.error("a provider report or explicit period is required")
            start = utc_datetime(args.period_start, "period_start")
            end = utc_datetime(args.period_end, "period_end")
            if start >= end:
                raise ValueError("period is empty or reversed")

        worker = None
        if args.database is not None:
            if not args.database.is_file():
                raise FileNotFoundError("worker database unavailable")
            worker = load_worker_usage(args.database, start, end)

        result = assess(
            start, end, provider_report=provider_report, worker_usage=worker,
            budget_usd=args.budget_usd,
            max_network_egress_bytes=args.max_network_egress_bytes,
            warning_percent=args.warning_percent, unit=args.unit,
            worker_transfer_rate=args.worker_transfer_usd_per_unit,
            worker_compute_rate=args.worker_compute_usd_per_hour,
        )
    except (OSError, ValueError, TypeError, sqlite3.Error, RecursionError) as exc:
        parser.exit(2, "error: operating-cost assessment failed: " + type(exc).__name__ + "\n")

    if args.database is not None and not result["worker_usage"]["available"]:
        result["unknown_thresholds"].append("worker-claim-history")
    result["unknown_thresholds"] = sorted(set(result["unknown_thresholds"]))
    print(json.dumps(result, indent=2))
    for alert in result["alerts"]:
        print("ALERT: " + json.dumps(alert, sort_keys=True), file=sys.stderr)
    if result["unknown_thresholds"]:
        return 2
    return int(bool(result["alerts"]))


if __name__ == "__main__":
    raise SystemExit(main())
