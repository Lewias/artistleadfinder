"""Run the local command the user approved and return bounded output."""

import base64
import os
import re
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from ..errors import UserError
from .workspace import shared_folder

TIME_LIMIT = 90
OUTPUT_LIMIT = 16_000
MAX_CAPTURE = 4_000_000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ENVIRONMENT = {
    "HOME",
    "USER",
    "LOGNAME",
    "PATH",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TMPDIR",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
}


def command_preview(workspace, call_id, command):
    if not workspace:
        raise UserError("Выберите рабочую папку перед запуском команды.")
    if not isinstance(command, str) or not command.strip() or len(command) > 6000:
        raise UserError("Нужна команда длиной до 6000 символов.")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", command):
        raise UserError("В команде есть невидимые управляющие символы.")
    cwd = shared_folder(workspace)
    if cwd != workspace:
        raise UserError("Рабочая папка изменилась. Выберите её снова.")
    return {"id": call_id, "command": command, "cwd": cwd}


def _stop(process, windows):
    if windows:
        try:
            subprocess.run(
                [
                    str(Path(os.environ["SystemRoot"]) / "System32/taskkill.exe"),
                    "/PID",
                    str(process.pid),
                    "/T",
                    "/F",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
                timeout=5,
                check=False,
            )
        finally:
            if process.poll() is None:
                process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=5)


def run_command(preview, stopping) -> dict:
    working = command_preview(preview["cwd"], preview["id"], preview["command"])
    command, cwd = working["command"], working["cwd"]
    if stopping.is_set():
        raise UserError("Задача остановлена.")
    windows = os.name == "nt"
    if windows:
        system = Path(os.environ["SystemRoot"]) / "System32"
        powershell = system / "WindowsPowerShell/v1.0/powershell.exe"
        script = (
            "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
            "$ProgressPreference = 'SilentlyContinue'\n" + command
        )
        encoded = base64.b64encode(script.encode("utf-16le")).decode()
        argv = [
            str(powershell),
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-OutputFormat",
            "Text",
            "-EncodedCommand",
            encoded,
        ]
    else:
        shell = "/bin/zsh" if Path("/bin/zsh").is_file() else "/bin/sh"
        argv = [shell, "-c", command]
    env = {name: value for name, value in os.environ.items() if name.upper() in ENVIRONMENT}
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(
            argv,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            creationflags=NO_WINDOW,
            start_new_session=not windows,
        ) as process:
            deadline = time.monotonic() + TIME_LIMIT
            reason = None
            while process.poll() is None:
                if stopping.wait(0.1):
                    reason = "cancelled"
                elif time.monotonic() >= deadline:
                    reason = "timeout"
                elif os.fstat(output.fileno()).st_size > MAX_CAPTURE:
                    reason = "output_limit"
                if reason:
                    _stop(process, windows)
                    break
            size = os.fstat(output.fileno()).st_size
            output.seek(max(0, size - OUTPUT_LIMIT))
            return {
                "directory": cwd,
                "exit_code": process.returncode,
                "output": output.read(OUTPUT_LIMIT).decode("utf-8", errors="replace"),
                "truncated": size > OUTPUT_LIMIT,
                **({"stopped": reason} if reason else {}),
            }
