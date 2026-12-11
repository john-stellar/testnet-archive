"""Deliver deduplicated administrator alerts through a local sendmail relay."""

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

RECIPIENT_ENV = "ARCHIVE_ADMIN_NOTIFICATION_EMAIL"
STATE_ENV = "ARCHIVE_ADMIN_NOTIFICATION_STATE"
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
COMPONENT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def resolve_recipient(recipient=None, *, environ=None):
    """Resolve and validate one explicit mailbox without accepting header injection."""
    values = os.environ if environ is None else environ
    if recipient is None:
        recipient = values.get(RECIPIENT_ENV)
    if recipient in (None, ""):
        return None
    if (not isinstance(recipient, str) or len(recipient) > 254
            or not EMAIL.fullmatch(recipient)):
        raise ValueError("Administrator notification recipient must be one mailbox address")
    return recipient


def _state_path(path=None, *, environ=None):
    values = os.environ if environ is None else environ
    if path is not None:
        return Path(path).expanduser().resolve()
    configured = values.get(STATE_ENV)
    if configured:
        return Path(configured).expanduser().resolve()
    state_directory = values.get("STATE_DIRECTORY")
    if state_directory:
        return (Path(state_directory).expanduser() / "admin-notifications.json").resolve()
    xdg_state = values.get("XDG_STATE_HOME")
    root = Path(xdg_state).expanduser() if xdg_state else Path.home() / ".local" / "state"
    return (root / "testnet-archive" / "admin-notifications.json").resolve()


def send_notification_email(recipient, component, alerts, *, run=None):
    """Submit one bounded alert batch to the host's sendmail-compatible relay."""
    recipient = resolve_recipient(recipient, environ={})
    if recipient is None:
        return False
    if not isinstance(component, str) or not COMPONENT.fullmatch(component):
        raise ValueError("Invalid administrator notification component")
    rows = list(alerts)
    if not rows:
        return False
    body = "\n".join(json.dumps(row, sort_keys=True, separators=(",", ":"),
                                 allow_nan=False) for row in rows)
    subject = "Testnet archive " + component + " alerts"
    message = ("To: " + recipient + "\nSubject: " + subject + "\n"
               "Content-Type: text/plain; charset=UTF-8\n\n" + body + "\n")
    runner = subprocess.run if run is None else run
    runner(["/usr/sbin/sendmail", "-oi", "-t"], input=message, text=True,
           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
           timeout=30, check=True)
    return True


def _read_state(path):
    if not path.exists():
        return {}
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode)
            or (os.name == "posix" and info.st_mode & 0o077)):
        raise ValueError("Administrator notification state must be a private regular file")
    state = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(state, dict):
        raise ValueError("Invalid administrator notification state")
    return state


def _save_state(path, state):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix="." + path.name + ".", suffix=".tmp", delete=False,
        ) as output:
            temporary = Path(output.name)
            os.fchmod(output.fileno(), 0o600)
            json.dump(state, output, sort_keys=True, allow_nan=False)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def notify_admin(component, alerts, *, recipient=None, state_path=None,
                 identity_fields=None, send=send_notification_email, environ=None):
    """Notify once per active condition; clear conditions re-arm future alerts.

    By default the complete alert object defines its identity. Monitors with
    volatile measurements can provide stable identity_fields such as
    ("kind", "endpoint") while retaining the full alert in the email.
    """
    recipient = resolve_recipient(recipient, environ=environ)
    if recipient is None:
        return 0
    if not isinstance(component, str) or not COMPONENT.fullmatch(component):
        raise ValueError("Invalid administrator notification component")
    fields = None
    if identity_fields is not None:
        if isinstance(identity_fields, str):
            raise ValueError("Notification identity fields must be a sequence of field names")
        fields = tuple(identity_fields)
        if not fields or len(set(fields)) != len(fields) or any(
                not isinstance(field, str) or not field for field in fields):
            raise ValueError("Notification identity fields must be unique nonempty names")
    rows = list(alerts)
    active = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Administrator alerts must be JSON objects")
        identity = row if fields is None else {field: row[field] for field in fields}
        encoded = json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False)
        key = hashlib.sha256((component + "\0" + encoded).encode("utf-8")).hexdigest()
        active[key] = row

    path = _state_path(state_path, environ=environ)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name == "posix" and path.parent.stat().st_mode & 0o077:
        raise ValueError("Administrator notification state directory must be private")
    lock_path = path.with_name(path.name + ".lock")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(lock_path, flags, 0o600)
    with os.fdopen(descriptor, "r+") as lock:
        if not stat.S_ISREG(os.fstat(lock.fileno()).st_mode):
            raise ValueError("Administrator notification lock must be a regular file")
        os.fchmod(lock.fileno(), 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = _read_state(path)
        sent = set(previous.get("sent", [])) if previous.get("recipient") == recipient else set()
        pending = [active[key] for key in sorted(active) if key not in sent]
        if pending:
            send(recipient, component, pending)
        _save_state(path, {"recipient": recipient, "sent": sorted(active)})
    return len(pending)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", action="store_true",
                        help="send a test notification through the configured local relay")
    parser.add_argument("--recipient", help="override ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    args = parser.parse_args(argv)
    if not args.test:
        parser.error("--test is required")
    try:
        recipient = resolve_recipient(args.recipient)
    except ValueError as exc:
        parser.error(str(exc))
    if recipient is None:
        parser.error("Configure --recipient or ARCHIVE_ADMIN_NOTIFICATION_EMAIL")
    alert = {"kind": "administrator-notification-test",
             "sent_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    try:
        send_notification_email(recipient, "test", [alert])
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, "Administrator notification failed: " + type(exc).__name__ + "\n")
    print("Administrator notification accepted by the local mail relay.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
