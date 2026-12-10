# Public asset activity endpoints

Checklist 0328 exposes reset-qualified asset references from imported Testnet indexes through a standalone read-only PostgreSQL HTTP service.

Run with the usual PostgreSQL environment:

    python3 -m pip install -r requirements-postgres.txt
    python3 tools/asset-activity-api.py --host 127.0.0.1 --port 8082

GET and HEAD paths use /api/v1/assets/{reset}/{kind}/.../{ledgers|transactions}. Kinds are native (no extra path), credit/{code}/{issuer-hex}, pool/{pool-id-hex}, and contract/{contract-id-hex}.

Reset is a valid YYYY-MM-DD date. Credit code is exact, case-sensitive, and 1–12 ASCII alphanumeric characters. Issuers, pool IDs, and contract IDs are lowercase 64-digit hex values representing 32-byte canonical identifiers. Decode G and C StrKeys to derive the hexadecimal IDs. Native XLM and an issued XLM asset are distinct.

Responses include schema, scope, reset_date, asset_key, resource, items, and next_cursor. Ledger items contain reset_date and ledger_sequence; transaction items also contain the zero-based application-order transaction_index. Results are in descending order. Use optional limit (1–1000, default 100) and next_cursor for cursor-based pagination, bound to the exact asset, reset, and resource.

Records are derived asset references, not balances, volume, successful execution, or proof of complete imported coverage. A transaction reference can reflect a failed transaction. An empty result does not establish absence outside indexed imported history.

Malformed requests return HTTP 400, unknown routes 404, unavailable database 503, and writes 405. GET/HEAD responses disable caching and set nosniff. Bind to loopback and deploy with managed TLS, concurrency limits, and a restricted read-only database role. No hosted infrastructure is provisioned by this change.
