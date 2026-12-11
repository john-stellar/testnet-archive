#!/usr/bin/env python3
"""Install and activate the archive worker on its dedicated persistent host."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

UNIT = "testnet-archive-worker.service"


def deploy(checkout, home, config_home, uid, run=subprocess.run):
    """Activate an existing reviewed checkout without replacing local overrides."""
    expected = home / ".local/share/testnet-archive"
    if uid == 0:
        raise ValueError("Run as the dedicated archive user, not root")
    if checkout.resolve() != expected.resolve():
        raise ValueError("Checkout must be at ~/.local/share/testnet-archive")
    if not config_home.is_absolute():
        raise ValueError("XDG_CONFIG_HOME must be absolute")
    python = checkout / ".venv/bin/python"
    source = checkout / "deploy/systemd" / UNIT
    if not python.is_file() or not os.access(python, os.X_OK):
        raise ValueError("Install the checkout's virtual environment first")
    unit_bytes = source.read_bytes()
    destination = config_home / "systemd/user" / UNIT
    if destination.is_symlink() or (
        destination.exists() and destination.read_bytes() != unit_bytes
    ):
        raise ValueError("Installed unit differs; review it manually before deployment")

    # Fail before changing the unit if the persistent user manager is unavailable.
    linger = run(
        ["loginctl", "show-user", str(uid), "--property=Linger", "--value"],
        check=True, capture_output=True, text=True,
    )
    if linger.stdout.strip() != "yes":
        raise ValueError("Enable lingering for the archive user before deployment")
    run(["systemctl", "--user", "show", "--property=Version"],
        check=True, stdout=subprocess.DEVNULL)
    run([str(python), "-u", "tools/imports/job-worker.py", "--help"],
        cwd=checkout, check=True, stdout=subprocess.DEVNULL)

    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        # Publish the complete file atomically; never overwrite a concurrent install.
        with tempfile.NamedTemporaryFile(dir=destination.parent) as temporary:
            temporary.write(unit_bytes)
            temporary.flush()
            os.chmod(temporary.name, 0o644)
            os.link(temporary.name, destination)
    run(["systemctl", "--user", "daemon-reload"], check=True)
    run(["systemctl", "--user", "enable", UNIT], check=True)
    # Restart also starts an inactive unit. Existing workers shut down at checkpoints.
    run(["systemctl", "--user", "restart", UNIT], check=True)
    run(["systemctl", "--user", "is-enabled", "--quiet", UNIT], check=True)
    run(["systemctl", "--user", "is-active", "--quiet", UNIT], check=True)


def main():
    home = Path.home()
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    try:
        deploy(Path(__file__).resolve().parents[2], home, config_home, os.getuid())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"Worker activation failed: {error}", file=sys.stderr)
        return 1
    print("Worker enabled and active; verify durable heartbeats and queue progress.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
