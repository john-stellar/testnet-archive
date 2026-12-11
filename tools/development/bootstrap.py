"""Create a clean local virtual environment using the CI dependency profiles."""

import re
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REQUIREMENTS = ("requirements.txt", "requirements-postgres.txt", "requirements-pool.txt")


def check_versions(root, python_version, node_version):
  expected_python = tuple(map(int, (root / ".python-version").read_text().strip().split(".")))
  expected_node = (root / ".node-version").read_text().strip()
  if tuple(python_version[:len(expected_python)]) != expected_python:
    raise ValueError(f"Use Python {'.'.join(map(str, expected_python))}")
  if not re.fullmatch(rf"v{re.escape(expected_node)}\.\d+\.\d+", node_version.strip()):
    raise ValueError(f"Use Node.js {expected_node}")


def bootstrap(root=ROOT):
  node = subprocess.check_output(["node", "--version"], text=True)
  check_versions(root, sys.version_info, node)
  target = root / ".venv"
  if target.exists() or target.is_symlink():
    raise ValueError(".venv already exists; remove or rename it before a clean bootstrap")
  venv.EnvBuilder(with_pip=True).create(target)
  python = target / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
  install = [str(python), "-m", "pip", "install"]
  for requirement in REQUIREMENTS:
    install.extend(["-r", str(root / requirement)])
  subprocess.run(install, cwd=root, check=True)
  subprocess.run([str(python), "-m", "pip", "check"], cwd=root, check=True)
  print(f"Local environment ready: {python}")


if __name__ == "__main__":
  try:
    bootstrap()
  except (ValueError, OSError, subprocess.CalledProcessError) as error:
    raise SystemExit(f"Bootstrap failed: {error}") from error
