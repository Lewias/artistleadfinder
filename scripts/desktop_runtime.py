"""Install the pinned Vercel Labs Agent Desktop binary for the current build host."""

import filecmp
import hashlib
import platform
import shutil
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "build" / "agent-desktop"
VERSION = "1.3.1"
LICENSE_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"
ARCHIVES = {
    ("Windows", "x86_64"): (
        "x86_64-pc-windows-msvc",
        "6ee4b1e078f4e78792e79f16e32e4a78b9919464aa3c55629b7e27ed53a08c13",
    ),
    ("Windows", "aarch64"): (
        "aarch64-pc-windows-msvc",
        "805f1f61890f9983fceaf38cda94a37a049c379435d65607db5cedd22c8ef97b",
    ),
    ("Darwin", "x86_64"): (
        "x86_64-apple-darwin",
        "469da10cfb68928c58caff88b92b30526e0ca895ac06bc86b7f533b1d9b309b3",
    ),
    ("Darwin", "aarch64"): (
        "aarch64-apple-darwin",
        "9b7b7cfc74892eab46c2c85d6cb7dc4863bf8dab0a222cfcfb8ae4604c69c86c",
    ),
}


def download_verified(url: str, path: Path, expected: str) -> None:
    if path.is_file():
        contents = path.read_bytes()
    else:
        for attempt in range(3):
            try:
                with urllib.request.urlopen(url, timeout=45) as response:
                    contents = response.read(12_000_000)
                break
            except OSError:
                if attempt == 2:
                    raise
                time.sleep(2)
    if hashlib.sha256(contents).hexdigest() != expected:
        raise ValueError(f"Agent Desktop download checksum did not match: {path}")
    if not path.is_file():
        path.write_bytes(contents)


def install_desktop() -> Path | None:
    system = platform.system()
    machine = platform.machine().casefold()
    machine = {"amd64": "x86_64", "arm64": "aarch64"}.get(machine, machine)
    if (system, machine) not in ARCHIVES:
        return None
    target, expected = ARCHIVES[system, machine]
    filename = f"agent-desktop-v{VERSION}-{target}.tar.gz"
    archive = CACHE / filename
    native = CACHE / "native"
    native.mkdir(parents=True, exist_ok=True)
    download_verified(
        f"https://github.com/vercel-labs/agent-desktop/releases/download/v{VERSION}/{filename}",
        archive,
        expected,
    )
    download_verified(
        f"https://raw.githubusercontent.com/vercel-labs/agent-desktop/v{VERSION}/LICENSE",
        native / "LICENSE",
        LICENSE_SHA256,
    )
    names = (
        ("agent-desktop.exe",)
        if system == "Windows"
        else ("agent-desktop", "agent-desktop-macos-helper")
    )
    with tarfile.open(archive, "r:gz") as tar:
        for name in names:
            [member] = [
                member for member in tar.getmembers() if Path(member.name).name == name
            ]
            if not member.isfile():
                raise ValueError(f"Agent Desktop archive has an invalid member: {name}")
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError(f"Cannot read Agent Desktop archive member: {name}")
            # Archive paths never determine output paths.
            temporary = native / f"{name}.tmp"
            with stream, temporary.open("wb") as out:
                shutil.copyfileobj(stream, out)
            temporary.chmod(0o755)
            destination = native / name
            if destination.is_file() and filecmp.cmp(temporary, destination, shallow=False):
                temporary.unlink()
                destination.chmod(0o755)
            else:
                temporary.replace(destination)
    return native / names[0]


if __name__ == "__main__":
    executable = install_desktop()
    if executable is None:
        sys.exit("Agent Desktop is unavailable for this build host.")
    print(f"Agent Desktop {VERSION} installed at {executable}")
