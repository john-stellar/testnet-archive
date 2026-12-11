#!/usr/bin/env python3
"""Check one deployment profile without contacting storage or databases."""

import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(argv=None, environ=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("public-api", "download", "storage"))
    args = parser.parse_args(argv)
    env = os.environ if environ is None else environ
    try:
        if args.profile == "storage":
            from tools.storage_environment import storage_settings
            storage_settings(env)
        else:
            from tools.public.environment import (
                validate_download_origin, validate_public_api_environment,
            )
            if args.profile == "public-api":
                validate_public_api_environment(env)
            else:
                validate_download_origin(env.get("ARCHIVE_PUBLIC_DOWNLOAD_ORIGIN"))
    except ValueError as exc:
        parser.error(str(exc))
    except ImportError:
        parser.error("Required deployment dependencies are not installed")
    print("Configuration valid: " + args.profile)


if __name__ == "__main__":
    main()
