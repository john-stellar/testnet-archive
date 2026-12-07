"""Versioned verification methods and actual runtime dependency versions."""
import platform
from importlib.metadata import version

BYTE_SEQUENCE = "sha256-zstd-canonical-xdr-sequence-v1"
CHECKPOINT = "sha256-zstd-canonical-xdr-header-chain-checkpoint-v1"
VERIFIER_VERSION = "1"
SOFTWARE_KEYS = ("python", "stellar-sdk", "xdrlib3", "zstandard")


def verification_provenance(algorithm):
    if algorithm not in (BYTE_SEQUENCE, CHECKPOINT):
        raise ValueError("unknown verification algorithm")
    return {
        "algorithm": algorithm,
        "verifier": "stellar-testnet-archive",
        "verifier_version": VERIFIER_VERSION,
        "software_versions": {
            "python": platform.python_version(),
            **{name: version(name) for name in SOFTWARE_KEYS if name != "python"},
        },
    }


def validate_recorded_provenance(value, algorithm):
    """Validate recorded claims, not the truth of the historical environment."""
    if (not isinstance(value, dict)
            or set(value) != {"algorithm", "verifier", "verifier_version", "software_versions"}
            or value["algorithm"] != algorithm
            or value["verifier"] != "stellar-testnet-archive"
            or value["verifier_version"] != VERIFIER_VERSION
            or not isinstance(value["software_versions"], dict)
            or set(value["software_versions"]) != set(SOFTWARE_KEYS)
            or any(not isinstance(v, str) or not 0 < len(v) <= 128
                   or not v.isascii() or not v.isprintable() or not v.strip()
                   for v in value["software_versions"].values())):
        raise ValueError("invalid recorded verification provenance")
    return value
