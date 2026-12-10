"""Operator-configured monetary budget checks for resolved import plans."""

from fractions import Fraction
import re

PREFIX = "TESTNET_ARCHIVE_IMPORT_"
STORAGE_LIMIT = PREFIX + "MONTHLY_STORAGE_BUDGET_USD"
PROCESSING_LIMIT = PREFIX + "PROCESSING_BUDGET_USD"
STORAGE_RATE = PREFIX + "MONTHLY_STORAGE_USD_PER_COMPRESSED_GB"
PROCESSING_RATE = PREFIX + "PROCESSING_USD_PER_COMPRESSED_GB"
DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")
GB = 10**9


def amount(value, name):
    if not isinstance(value, str) or len(value) > 32 or not DECIMAL.fullmatch(value):
        raise ValueError(name + " must be a finite nonnegative decimal")
    return Fraction(value)


def cents(value):
    scaled = value * 100
    whole = -(-scaled.numerator // scaled.denominator)
    return f"{whole // 100}.{whole % 100:02d}"


class ImportBudget:
    """Compare gross whole-batch costs with independent monthly and one-time caps."""

    def __init__(self, policies):
        self.policies = tuple(policies)

    @classmethod
    def from_settings(cls, settings):
        policies = []
        for name, limit_key, rate_key in (
            ("monthly_storage", STORAGE_LIMIT, STORAGE_RATE),
            ("one_time_processing", PROCESSING_LIMIT, PROCESSING_RATE),
        ):
            limit, rate = settings.get(limit_key), settings.get(rate_key)
            if limit is None and rate is None:
                continue
            if limit is None or rate is None:
                raise ValueError(limit_key + " and " + rate_key + " must be configured together")
            parsed_limit = amount(limit, limit_key)
            if (parsed_limit * 100).denominator != 1:
                raise ValueError(limit_key + " must specify whole cents")
            policies.append((name, parsed_limit, amount(rate, rate_key), rate))
        return cls(policies)

    def apply(self, plan):
        """Return a server-side preflight decision; never start an import."""
        if not self.policies:
            return "200 OK", plan
        # Use gross listed bytes rather than assuming retained objects or
        # previously processed records can be excluded from a budget.
        size = sum(row["size_bytes"] for row in plan["objects"])
        complete = not plan["missing_ranges"]
        checks = []
        for name, limit, rate, rate_text in self.policies:
            estimate = Fraction(size, GB) * rate
            checks.append({
                "kind": name,
                "limit_usd": cents(limit),
                "estimated_usd": cents(estimate),
                "usd_per_compressed_gb": rate_text,
                "status": "exceeded" if estimate > limit else (
                    "incomplete" if not complete else "within_budget"),
            })
        assessment = {
            "currency": "USD",
            "compressed_bytes": size,
            "billing_unit_bytes": GB,
            "checks": checks,
            "scope": "Gross listed whole batches; operator-supplied cost per decimal compressed GB. "
                     "Storage is monthly at constant capacity; processing is one-time. "
                     "Rounded upward to cents for display; comparison uses unrounded costs. "
                     "Missing history is not priced. This is a planning proxy, not a provider "
                     "bill, actual resource measurement, or runtime spending guarantee.",
        }
        failed = [row for row in checks if row["status"] != "within_budget"]
        if failed:
            reasons = [row["kind"].replace("_", " ") + ": " +
                       row["estimated_usd"] + " USD estimated vs " + row["limit_usd"] +
                       " USD limit" for row in failed if row["status"] == "exceeded"]
            if not complete:
                reasons.append("uncovered history prevents complete budget assessment")
            return "422 Unprocessable Entity", {
                "error": "Import budget preflight blocked: " + "; ".join(reasons) + ".",
                "budget": assessment,
            }
        return "200 OK", {**plan, "budget": assessment}
