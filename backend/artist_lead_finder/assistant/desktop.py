"""Vercel Agent Desktop through task-scoped, semantic window controls."""

import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from ..errors import UserError

MAX_NODES = 220
MAX_TEXT = 4000
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def executable() -> Path:
    bundled = getattr(sys, "_MEIPASS", None)
    root = (
        Path(bundled) / "agent-desktop"
        if bundled
        else Path(__file__).resolve().parents[3] / "build" / "agent-desktop" / "native"
    )
    return root / ("agent-desktop.exe" if os.name == "nt" else "agent-desktop")


class Desktop:
    def __init__(self):
        self._state = None
        self._windows = {}
        self._approved = {}
        self._window = None
        self._refs = {}

    def close(self):
        if self._state is not None:
            self._state.cleanup()
            self._state = None
        self._windows.clear()
        self._approved.clear()
        self._window = None
        self._refs.clear()

    def _run(self, *args, stdin=None):
        binary = executable()
        if not binary.is_file():
            raise UserError("Agent Desktop недоступен на этом устройстве.")
        if self._state is None:
            self._state = tempfile.TemporaryDirectory(
                prefix="verse-desktop-", ignore_cleanup_errors=True
            )
            if os.name == "nt":
                self._protect_windows_state()
        env = {**os.environ, "AGENT_DESKTOP_HOME": self._state.name}
        for key in ("AGENT_DESKTOP_SESSION", "AGENT_DESKTOP_AGENT_ID"):
            env.pop(key, None)
        try:
            process = subprocess.run(
                [str(binary), *args],
                env=env,
                input=stdin if stdin is not None else "",
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=17,
                creationflags=NO_WINDOW,
            )
            envelope = json.loads(process.stdout)
            if not isinstance(envelope, dict):
                raise ValueError()
        except subprocess.TimeoutExpired:
            raise UserError(
                "Agent Desktop не ответил вовремя. Снимите состояние окна перед повтором."
            ) from None
        except (OSError, ValueError):
            raise UserError("Agent Desktop не вернул ответ. Проверьте доступность окна.") from None
        if envelope.get("ok") is True and process.returncode == 0:
            return envelope.get("data")
        error = envelope.get("error") or {}
        code = str(error.get("code") or "UNKNOWN")
        if code in {"STALE_REF", "AMBIGUOUS_TARGET", "SNAPSHOT_NOT_FOUND"}:
            raise UserError(
                f"Agent Desktop ({code}): снимите окно заново и выберите актуальный элемент."
            )
        message = str(error.get("message") or "Не удалось выполнить действие.")[:400]
        if (error.get("disposition") or {}).get("retry") != "safe":
            message += " Снимите состояние окна перед повтором."
        raise UserError(f"Agent Desktop ({code}): {message}")

    def _protect_windows_state(self):
        tools = Path(os.environ["SystemRoot"]) / "System32"
        try:
            user = subprocess.run(
                [str(tools / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
                capture_output=True,
                text=True,
                errors="replace",
                check=True,
                timeout=5,
                creationflags=NO_WINDOW,
            )
            sid = next(csv.reader(user.stdout.splitlines()))[1].strip()
            if not re.fullmatch(r"S-1-[0-9-]+", sid):
                raise ValueError()
            # Agent Desktop requires snapshots to inherit an ACL with trusted principals only.
            subprocess.run(
                [
                    str(tools / "icacls.exe"),
                    self._state.name,
                    "/inheritance:r",
                    "/grant:r",
                    f"*{sid}:(OI)(CI)F",
                    "*S-1-5-18:(OI)(CI)F",
                    "*S-1-5-32-544:(OI)(CI)F",
                ],
                capture_output=True,
                check=True,
                timeout=8,
                creationflags=NO_WINDOW,
            )
            # Python's Windows mode 0700 grants Owner Rights. The explicit user SID
            # above replaces that alias for Agent Desktop's private-file checks.
            subprocess.run(
                [str(tools / "icacls.exe"), self._state.name, "/remove:g", "*S-1-3-4"],
                capture_output=True,
                check=True,
                timeout=8,
                creationflags=NO_WINDOW,
            )
        except (OSError, ValueError, IndexError, StopIteration, subprocess.SubprocessError):
            self.close()
            raise UserError("Не удалось создать защищённую папку Agent Desktop.") from None

    def help(self, guide):
        if guide not in ("desktop", "platform"):
            raise UserError("Выберите инструкцию desktop или platform.")
        result = self._run("skills", "get", guide)
        return {"guide": result["content"].split("## Sandboxes", 1)[0][:8000]}

    def windows(self, app):
        if not isinstance(app, str) or len(app) > 200:
            raise UserError("Укажите название приложения из списка Agent Desktop.")
        rows = self._run("list-windows", "--timeout-ms", "5000")
        if not app.strip():
            return {"apps": sorted({row["app_name"] for row in rows}, key=str.casefold)}
        matching = [row for row in rows if row["app_name"].casefold() == app.strip().casefold()]
        if not matching:
            raise UserError("Открытого окна этого приложения нет. Проверьте имя приложения.")
        self._windows.update({row["id"]: row for row in matching})
        return {
            "windows": [
                {
                    "id": row["id"],
                    "app": row["app_name"],
                    "title": str(row.get("title") or "")[:220],
                    "minimized": row.get("minimized", False),
                }
                for row in matching
            ]
        }

    def snapshot(self, window_id, root, authorize):
        if not isinstance(window_id, str) or window_id not in self._windows:
            raise UserError("Сначала получите ID окна через desktop_windows.")
        window = self._windows[window_id]
        if root:
            if not isinstance(root, str) or root not in self._refs or self._window != window_id:
                raise UserError("Нужна свежая ссылка из снимка этого окна.")
            target = ["--root", root]
        else:
            rows = self._run("list-windows", "--timeout-ms", "5000")
            current = next(
                (
                    row
                    for row in rows
                    if row["id"] == window_id
                    and row["pid"] == window["pid"]
                    and row.get("process_instance") == window.get("process_instance")
                ),
                None,
            )
            if current is None:
                raise UserError("Окно закрылось или изменилось. Обновите список окон.")
            window = self._windows[window_id] = current
            identity = (window["pid"], window.get("process_instance"))
            if self._approved.get(window_id) != identity:
                authorize(
                    "desktop_access",
                    {"app": window["app_name"], "window": str(window.get("title") or "")[:220]},
                )
                self._approved[window_id] = identity
            target = ["--window-id", window_id]
        self._refs.clear()
        self._window = window_id
        result = self._run(
            "snapshot", *target, "--compact", "--max-depth", "16", "--timeout-ms", "9500"
        )
        nodes = []
        truncated = False

        def collect(node, parent=None, depth=0):
            nonlocal truncated
            if len(nodes) >= MAX_NODES:
                truncated = True
                return
            role = node.get("role", "")
            ref = node.get("ref_id")
            item = {
                "role": role,
                "name": str(node.get("name") or "")[:240],
                "depth": depth,
            }
            if parent:
                item["parent"] = parent
            if ref:
                item["ref"] = ref
                self._refs[ref] = item
            if role not in {"password", "secure_text_field"} and node.get("value"):
                item["value"] = str(node["value"])[:240]
            if node.get("children_count"):
                item["children_count"] = node["children_count"]
            nodes.append(item)
            for child in node.get("children", []):
                collect(child, ref or parent, depth + 1)

        if isinstance(result.get("tree"), dict):
            collect(result["tree"])
        return {
            "window_id": window_id,
            "app": window["app_name"],
            "title": str(window.get("title") or "")[:220],
            "complete": bool(result.get("complete", True)) and not truncated,
            "nodes": nodes,
        }

    def action(self, params, authorize, stopped):
        ref = params.get("ref")
        if not isinstance(ref, str) or ref not in self._refs:
            raise UserError("Нужна свежая ссылка из desktop_snapshot.")
        action = params.get("action")
        target = self._refs[ref]
        window = self._windows[self._window]
        stdin = None
        if action == "click":
            args = ["click", ref]
        elif action == "set_value":
            stdin = params.get("text")
            if not isinstance(stdin, str) or not 0 < len(stdin) <= MAX_TEXT:
                raise UserError(f"Укажите значение до {MAX_TEXT} символов.")
            args = ["set-value", ref, "--stdin"]
        elif action == "scroll":
            direction = params.get("direction")
            if direction not in ("up", "down", "left", "right"):
                raise UserError("Укажите направление прокрутки.")
            args = ["scroll", ref, "--direction", direction]
        else:
            raise UserError("Неизвестное действие Agent Desktop.")
        if action != "scroll":
            authorize(
                "desktop_action",
                {
                    "app": window["app_name"],
                    "window": str(window.get("title") or "")[:220],
                    "action": action,
                    "element": {"name": target["name"], "role": target["role"]},
                    **({"text": stdin} if stdin is not None else {}),
                },
            )
        if stopped():
            raise UserError("Задача остановлена.")
        self._refs.clear()
        result = self._run(*args, "--timeout-ms", "6000", stdin=stdin)
        return {
            "action": action,
            "disposition": result.get("disposition") if isinstance(result, dict) else None,
        }
