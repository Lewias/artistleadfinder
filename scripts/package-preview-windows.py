"""Package and smoke-test the built Windows preview or private draft."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]

EXE = "artist-lead-finder.exe"
START = (
    '@echo off\r\n'
    'setlocal\r\n'
    'set "ARTIST_LEAD_FINDER_DATA=%~dp0data"\r\n'
    'start "" /D "%~dp0." "%~dp0artist-lead-finder.exe"\r\n'
    'endlocal\r\n'
)


def main() -> None:
    preview = os.environ.get("ALF_PREVIEW_BUILD") == "1"
    draft = os.environ.get("ALF_DRAFT_BUILD") == "1"
    if os.name != "nt" or preview == draft:
        raise SystemExit("Choose the Windows preview or private draft channel.")
    name = "ArtistLeadFinder-Preview-windows-x64" if preview else "ArtistLeadFinder-Portable-windows-x64"
    sidecar = ROOT / "src-tauri/core/artist-core"
    assert (sidecar / "artist-core.exe").is_file() and (sidecar / "_internal").is_dir()
    with tempfile.TemporaryDirectory(prefix="alf-preview-") as temporary:
        scratch = Path(temporary)
        folder = scratch / name
        folder.mkdir()
        shutil.copyfile(ROOT / "src-tauri/target/release" / EXE, folder / EXE)
        shutil.copytree(sidecar, folder / "core")
        (folder / "Start-Portable.cmd").write_bytes(START.encode("ascii"))
        archive = scratch / f"{name}.zip"
        with ZipFile(archive, "w", ZIP_DEFLATED, compresslevel=5) as zip_file:
            for path in sorted(folder.rglob("*")):
                if path.is_file():
                    zip_file.write(path, path.relative_to(scratch).as_posix())
        with ZipFile(archive) as zip_file:
            zip_file.extractall(scratch / "verified")
        unpacked = scratch / "verified" / name
        for script, binary in (
            ("smoke-sidecar.py", unpacked / "core/artist-core.exe"),
            ("smoke-scout.py", unpacked / EXE),
        ):
            subprocess.run([sys.executable, str(ROOT / "scripts" / script), str(binary)],
                           check=True, cwd=ROOT, timeout=180)
        artifacts = ROOT / "artifacts"
        artifacts.mkdir(exist_ok=True)
        shutil.copyfile(archive, artifacts / archive.name)
        print(artifacts / archive.name)


if __name__ == "__main__":
    main()
