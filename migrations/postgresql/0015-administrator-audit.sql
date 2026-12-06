-- Administrator request observations are private and append-only for runtime roles.
-- The hosted migration runner targets archive_internal, never the public projection.
DO $audit$
BEGIN
    IF current_schema() IN ('archive', 'archive_control') THEN
        RAISE EXCEPTION 'Administrator audit requires the private migration schema';
    END IF;
END
$audit$;

CREATE TABLE administrator_audit (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    request_id UUID NOT NULL,
    observed_at_utc TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
        CHECK (isfinite(observed_at_utc)),
    principal TEXT CHECK (principal = 'administrator'),
    method TEXT NOT NULL CHECK (method IN (
        'GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'OTHER'
    )),
    route TEXT NOT NULL CHECK (route IN (
        '/admin/whoami', '/admin/imports', 'unregistered'
    )),
    event TEXT NOT NULL CHECK (event IN (
        'denied', 'authenticated', 'response', 'error'
    )),
    status INTEGER CHECK (status BETWEEN 100 AND 599),
    reason TEXT,
    CHECK (
        (event = 'denied' AND principal IS NULL AND status IS NOT NULL
            AND reason IS NOT NULL AND (
                (status = 403 AND reason = 'https_required')
                OR (status = 400 AND reason = 'query_not_supported')
                OR (status = 401 AND reason = 'authentication_failed')
            ))
        OR (event = 'authenticated' AND principal IS NOT NULL
            AND status IS NULL AND reason IS NULL)
        OR (event = 'response' AND principal IS NOT NULL
            AND status IS NOT NULL AND reason IS NULL)
        OR (event = 'error' AND principal IS NOT NULL
            AND status IS NULL AND reason IS NOT NULL AND reason = 'handler_failed')
    )
);

REVOKE ALL ON administrator_audit FROM PUBLIC;
REVOKE ALL ON SEQUENCE administrator_audit_id_seq FROM PUBLIC;

CREATE INDEX administrator_audit_request_idx ON administrator_audit (request_id, id);
CREATE INDEX administrator_audit_time_idx ON administrator_audit (observed_at_utc, id);
