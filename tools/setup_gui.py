"""Fetch the official TMF8829 EVM GUI release and Windows installer."""

import argparse
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen


TOOLS = Path(__file__).resolve().parent
REPOSITORY = "https://github.com/ams-OSRAM/tmf8829_evm_gui"
VERSION = "2.31.1"
INSTALLER_NAME = f"TMF8829_EVM_GUI_EvalSW_v{VERSION.replace('.', '-')}.exe"
INSTALLER_SHA256 = "44526a86a01838cfb44c0368f962629a813bd4529e356ea5c76c656c7e260242"


def clone_release_repo():
    destination = TOOLS / "tmf8829_evm_gui"
    if destination.is_dir():
        print(f"Using existing GUI repository at {destination}", flush=True)
        return

    print(f"Cloning the official GUI release repository at {VERSION}...", flush=True)
    with TemporaryDirectory(dir=TOOLS, prefix=".gui-clone-") as staging:
        checkout = Path(staging) / destination.name
        subprocess.run(
            ["git", "-c", "advice.detachedHead=false", "clone", "--quiet", "--depth", "1",
             "--branch", VERSION, f"{REPOSITORY}.git", str(checkout)],
            check=True,
        )
        checkout.rename(destination)


def get_installer():
    installer = TOOLS / "tmf8829_evm_gui_release" / VERSION / INSTALLER_NAME
    if installer.is_file():
        with installer.open("rb") as downloaded:
            if hashlib.sha256(downloaded.read()).hexdigest() == INSTALLER_SHA256:
                print(f"Using verified installer at {installer}", flush=True)
                return installer

    installer.parent.mkdir(parents=True, exist_ok=True)
    url = f"{REPOSITORY}/releases/download/{VERSION}/{INSTALLER_NAME}"
    print(f"Downloading the official Windows installer ({VERSION})...", flush=True)
    with TemporaryDirectory(dir=installer.parent) as staging:
        download = Path(staging) / INSTALLER_NAME
        digest = hashlib.sha256()
        with urlopen(url, timeout=60) as response, download.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
        if digest.hexdigest() != INSTALLER_SHA256:
            raise ValueError("The downloaded installer did not match the published SHA-256.")
        download.replace(installer)

    print(f"Verified installer saved at {installer}", flush=True)
    return installer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="Open the interactive Windows installer")
    args = parser.parse_args()
    if args.install and sys.platform != "win32":
        parser.error("--install requires Windows")

    clone_release_repo()
    installer = get_installer()
    if args.install:
        print("Opening the installer. Follow the prompts in Windows.", flush=True)
        os.startfile(installer)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f"GUI setup failed: {error}")
