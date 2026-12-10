"""Content security policy for public data-only HTTP responses."""

PUBLIC_DATA_CSP = (
    "default-src 'none'; object-src 'none'; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'"
)


class PublicSecurityHeaders:
    """Apply the policy to all responses, including errors and streaming downloads."""

    def end_headers(self):
        self.send_header("Content-Security-Policy", PUBLIC_DATA_CSP)
        super().end_headers()
