"""Fail-closed authorization for a dedicated WSGI administrative application."""


def administrator_accounts(configured):
    """Parse explicitly configured, exact account identifiers; never grant by default."""
    if configured is None or configured == "":
        return frozenset()
    if not isinstance(configured, str):
        raise ValueError("Administrator account configuration must be a string")
    accounts = [account.strip() for account in configured.split(",")]
    if any(not account or any(not char.isprintable() or char.isspace()
                              for char in account) for account in accounts):
        raise ValueError("Invalid administrator account configuration")
    return frozenset(accounts)


def require_administrator(application, configured_accounts=None):
    """Wrap every administrative request after trusted server-side authentication.

    REMOTE_USER must be set by the authentication layer, not copied from a
    client header. Use a stable account identifier from a single identity realm.
    """
    allowed = administrator_accounts(configured_accounts)

    def authorized_application(environ, start_response):
        account = environ.get("REMOTE_USER")
        if isinstance(account, str) and account in allowed:
            return application(environ, start_response)
        body = b"Forbidden\n"
        start_response("403 Forbidden", [
            ("Content-Type", "text/plain; charset=utf-8"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ])
        return [body]

    return authorized_application
