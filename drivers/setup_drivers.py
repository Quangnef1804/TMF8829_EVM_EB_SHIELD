"""Fetch the official ams OSRAM drivers used by this project."""

import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


DRIVERS_DIR = Path(__file__).resolve().parent
DRIVER_REVISIONS = {
    "tmf8829_driver_python": "cae8ff11e4ae7a18e494e5031daf7b92f79e7410",
    "tmf8829_driver_arduino": "61567895ff0d960f705c39ef9137c0bbb2d5d3d2",  # v1.2.5
}


def main():
    for name, revision in DRIVER_REVISIONS.items():
        destination = DRIVERS_DIR / name
        if destination.is_dir():
            print(f"Using existing driver at {destination}", flush=True)
            continue

        url = f"https://github.com/ams-OSRAM/{name}.git"
        print(f"Fetching {name} at {revision[:7]}...", flush=True)
        with TemporaryDirectory(dir=DRIVERS_DIR, prefix=".driver-") as staging:
            checkout = Path(staging) / name
            subprocess.run(["git", "clone", "--quiet", "--no-checkout", url, str(checkout)], check=True)
            subprocess.run(["git", "-C", str(checkout), "checkout", "--quiet", "--detach", revision], check=True)
            checkout.rename(destination)
        print(f"Installed {name}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Driver setup failed: {error}")
