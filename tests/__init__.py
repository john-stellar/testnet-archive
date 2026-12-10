"""Archive test suites and shared fixtures."""

from pathlib import Path
import sys

# Make local tools available independently of test discovery order.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
