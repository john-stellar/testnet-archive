"""HTTP caching for completed, public historical record representations."""

# Keep freshness bounded so corrections and reimports can become visible.
HISTORICAL_CACHE_CONTROL = "public, max-age=300, must-revalidate"
NO_STORE = "no-store"


def record_cache_control(status, method, immutable_record):
    if status == 200 and method in ("GET", "HEAD") and immutable_record:
        return HISTORICAL_CACHE_CONTROL
    return NO_STORE
