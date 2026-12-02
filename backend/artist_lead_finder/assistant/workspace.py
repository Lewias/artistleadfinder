"""File operations in the folder explicitly shared with the assistant."""

import codecs
import csv
import io
import os
import re
import stat
import tempfile
from decimal import Context, Decimal
from fnmatch import fnmatchcase
from hashlib import sha256
from itertools import islice
from pathlib import Path

from ..errors import UserError
from .beats import AUDIO, scan_beats
from .images import FORMATS, MAX_IMAGE_BYTES, image_block

READABLE = {
    ".txt",
    ".md",
    ".rst",
    ".csv",
    ".tsv",
    ".json",
    ".jsonl",
    ".log",
    ".toml",
    ".ini",
    ".cfg",
    ".yaml",
    ".yml",
    ".xml",
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".tsx",
    ".css",
    ".scss",
    ".html",
    ".htm",
    ".sql",
    ".rs",
    ".go",
    ".java",
    ".kt",
    ".cs",
    ".c",
    ".h",
    ".cpp",
    ".sh",
    ".ps1",
    ".bat",
    ".cmd",
}
EDITABLE = READABLE - {".log"}
REPORTS = {".txt", ".md", ".json"}
MAX_BYTES = 2_000_000
MAX_ROWS = 25_000
MAX_CHANGE = 12_000
MAX_PATCH_EDITS = 20


def shared_folder(value: str) -> str:
    try:
        if not isinstance(value, str):
            raise TypeError
        candidate = Path(value)
        if (
            value.startswith(("\\\\.\\", "\\\\?\\"))
            or not candidate.is_absolute()
            or not candidate.is_dir()
        ):
            raise ValueError
        return str(candidate.resolve(strict=True))
    except (ValueError, TypeError, OSError, RuntimeError):
        raise UserError("Укажите полный путь к существующей папке.") from None


class TaskWorkspace:
    def __init__(self, root: Path):
        self.root = root

    def _path(self, value: str) -> Path:
        if not isinstance(value, str) or len(value) > 512:
            raise UserError("Укажите путь относительно выбранной папки.")
        parts = value.replace("\\", "/").split("/") if value not in ("", ".") else []
        if any(
            not part
            or part.startswith(".")
            or part.rstrip(" .") != part
            or any(char in part for char in ':<>|?*"\x00')
            or Path(part).is_reserved()
            for part in parts
        ):
            raise UserError("Укажите путь относительно выбранной папки.")
        if not self.root.is_dir() or self.root.resolve() != self.root:
            raise UserError("Выбранная папка изменилась. Выберите её снова.")
        node = self.root
        for part in parts:
            node /= part
            if node.is_symlink() or node.is_junction():
                raise UserError("Ссылки на другие файлы и папки недоступны.")
        if not node.resolve().is_relative_to(self.root):
            raise UserError("Файл находится вне выбранной папки.")
        return node

    def list(self, path="") -> dict:
        folder = self._path(path)
        if not folder.is_dir():
            raise UserError("Папка не найдена.")
        files = []
        scanned = list(islice(folder.iterdir(), 301))
        for entry in scanned[:300]:
            if entry.name.startswith(".") or entry.is_symlink() or entry.is_junction():
                continue
            if entry.is_dir() or entry.is_file():
                files.append(
                    {"path": entry.relative_to(self.root).as_posix(), "directory": entry.is_dir()}
                )
        return {
            "folder": self.root.name or self.root.anchor,
            "files": sorted(files, key=lambda item: item["path"].casefold())[:80],
            "truncated": len(files) > 80 or len(scanned) > 300,
        }

    def find(self, path="", pattern="*", contains="", *, cancelled) -> dict:
        folder = self._path(path)
        if not folder.is_dir():
            raise UserError("Папка не найдена.")
        if (
            not isinstance(pattern, str)
            or not 1 <= len(pattern) <= 160
            or not isinstance(contains, str)
            or len(contains) > 200
        ):
            raise UserError("Укажите короткую маску имени и, при необходимости, фрагмент текста.")
        pattern, needle = pattern.casefold().replace("\\", "/"), contains.casefold()
        matches, inspected, read_bytes = [], 0, 0
        for base, directories, files in os.walk(folder):
            if cancelled():
                raise UserError("Поиск файлов остановлен.")
            directory = Path(base)
            directories[:] = sorted(
                name
                for name in directories
                if not name.startswith(".")
                and not (directory / name).is_symlink()
                and not (directory / name).is_junction()
            )
            inspected += len(directories)
            for name in sorted(files):
                if cancelled():
                    raise UserError("Поиск файлов остановлен.")
                inspected += 1
                if inspected > 4000 or read_bytes > 8_000_000 or len(matches) >= 30:
                    return {"matches": matches, "truncated": True}
                file = directory / name
                relative = file.relative_to(self.root).as_posix()
                if name.startswith(".") or not (
                    fnmatchcase(name.casefold(), pattern)
                    or fnmatchcase(relative.casefold(), pattern)
                ):
                    continue
                try:
                    if not self._path(relative).is_file():
                        continue
                    match = {"path": relative}
                    if needle:
                        data, raw = self._read_text(relative, READABLE)
                        read_bytes += len(raw)
                        for number, line in enumerate(data.splitlines(), 1):
                            if needle in line.casefold():
                                match.update(line=number, text=line[:320])
                                break
                        else:
                            continue
                    matches.append(match)
                except (OSError, UserError, ValueError):
                    continue
            if inspected > 4000:
                return {"matches": matches, "truncated": True}
        return {"matches": matches, "truncated": False}

    def beats(self, *, cancelled, **filters) -> dict:
        result = scan_beats(self._path("."), cancelled=cancelled, **filters)
        return {"folder": self.root.name or self.root.anchor, **result}

    def audio_attachment(self, path: str) -> Path:
        file = self._path(path)
        if file.suffix.lower() not in AUDIO or not file.is_file():
            raise UserError("Аудиофайл в выбранной папке не найден.")
        return file

    def image(self, path: str) -> dict:
        file = self._path(path)
        if file.suffix.lower() not in FORMATS or not file.is_file():
            raise UserError("Изображение не найдено или его формат не поддерживается.")
        with file.open("rb") as stream:
            return image_block(stream.read(MAX_IMAGE_BYTES + 1), file.name)

    def _read_text(self, path, allowed, *, single_link=False) -> tuple[str, bytes]:
        file = self._path(path)
        if file.suffix.lower() not in allowed or not file.is_file():
            raise UserError("Файл не найден или его формат не поддерживается.")
        with file.open("rb") as stream:
            if single_link and os.fstat(stream.fileno()).st_nlink != 1:
                raise UserError("Файлы с жёсткими ссылками нельзя изменять через file_patch.")
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise UserError("Файл должен быть не больше 2 МБ.")
        if b"\x00" in raw:
            raise UserError("Файл должен быть текстовым в UTF-8.")
        try:
            return raw.decode("utf-8-sig"), raw
        except UnicodeDecodeError:
            raise UserError("Сохраните файл в UTF-8.") from None

    def read(self, path, start_line=1) -> dict:
        if type(start_line) is not int or start_line < 1:
            raise UserError("Номер строки должен быть положительным целым числом.")
        data, raw = self._read_text(path, READABLE)
        lines = data.splitlines()
        start = min(start_line - 1, len(lines))
        end = start
        size = 0
        while end < len(lines) and end - start < 300 and size + len(lines[end]) <= 10_000:
            size += len(lines[end]) + 1
            end += 1
        if end == start and start < len(lines):
            raise UserError(
                "Строка слишком длинная для чтения. Для таблицы используйте анализ CSV."
            )
        return {
            "path": path,
            "text": "\n".join(lines[start:end]),
            "total_lines": len(lines),
            "next_line": end + 1 if end < len(lines) else None,
            "revision": sha256(raw).hexdigest(),
        }

    def create(self, path, content) -> dict:
        file = self._path(path)
        if file.suffix.lower() not in EDITABLE:
            raise UserError("Выберите имя поддерживаемого текстового файла.")
        if not isinstance(content, str) or len(content) > MAX_CHANGE or "\x00" in content:
            raise UserError(f"Укажите текст UTF-8 до {MAX_CHANGE} символов.")
        data = content.encode("utf-8")
        if not file.parent.is_dir():
            raise UserError("Папка для нового файла должна существовать.")
        try:
            with file.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            raise UserError(
                "Файл с таким именем уже есть. Для изменения используйте file_edit."
            ) from None
        return {
            "created": file.relative_to(self.root).as_posix(),
            "revision": sha256(data).hexdigest(),
        }

    def edit(self, path, revision, old_text, new_text) -> dict:
        self._validate_edit(old_text, new_text)
        return self._apply_edits(path, revision, [(old_text, new_text)])

    def patch(self, path, revision, edits) -> dict:
        if not isinstance(edits, list) or not 1 <= len(edits) <= MAX_PATCH_EDITS:
            raise UserError(f"Укажите от 1 до {MAX_PATCH_EDITS} замен для одного файла.")
        fragments = []
        for edit in edits:
            if not isinstance(edit, dict) or edit.keys() != {"old_text", "new_text"}:
                raise UserError("Для каждой замены нужны только old_text и new_text.")
            old_text, new_text = edit["old_text"], edit["new_text"]
            self._validate_edit(old_text, new_text)
            fragments.append((old_text, new_text))
        if any(sum(map(len, side)) > MAX_CHANGE for side in zip(*fragments)):
            raise UserError(f"Суммарный размер фрагментов каждого вида — до {MAX_CHANGE} символов.")
        result = self._apply_edits(path, revision, fragments, single_link=True)
        return {**result, "edit_count": len(fragments)}

    @staticmethod
    def _validate_edit(old_text, new_text):
        if (
            not isinstance(old_text, str)
            or not 1 <= len(old_text) <= MAX_CHANGE
            or "\x00" in old_text
            or not isinstance(new_text, str)
            or len(new_text) > MAX_CHANGE
            or "\x00" in new_text
        ):
            raise UserError(f"Для замены укажите фрагменты текста до {MAX_CHANGE} символов.")

    def _apply_edits(self, path, revision, fragments, *, single_link=False) -> dict:
        file = self._path(path)
        text, raw = self._read_text(path, EDITABLE, single_link=single_link)
        if sha256(raw).hexdigest() != revision:
            raise UserError("Файл изменился. Прочитайте его заново перед правкой.")
        # file_read presents logical lines, including for Windows files.
        crlf = "\r\n"
        newline = crlf if crlf in text and "\n" not in text.replace(crlf, "") else "\n"
        # Match every fragment against the same snapshot, not against earlier replacements.
        spans = []
        for old_text, new_text in fragments:
            old_text = old_text.replace(crlf, "\n").replace("\n", newline)
            new_text = new_text.replace(crlf, "\n").replace("\n", newline)
            position = text.find(old_text)
            if position < 0 or position != text.rfind(old_text):
                raise UserError("Фрагмент должен встречаться ровно один раз. Добавьте контекст.")
            spans.append((position, position + len(old_text), new_text))
        parts, cursor = [], 0
        for start, end, replacement in sorted(spans):
            if start < cursor:
                raise UserError("Фрагменты не должны пересекаться.")
            parts.extend((text[cursor:start], replacement))
            cursor = end
        parts.append(text[cursor:])
        data = "".join(parts).encode("utf-8")
        if raw.startswith(codecs.BOM_UTF8):
            data = codecs.BOM_UTF8 + data
        if len(data) > MAX_BYTES:
            raise UserError("Файл после правки должен быть не больше 2 МБ.")
        if data != raw:
            with tempfile.TemporaryDirectory(prefix=".verse-edit-", dir=file.parent) as directory:
                temporary = Path(directory) / file.name
                temporary.write_bytes(data)
                temporary.chmod(stat.S_IMODE(file.stat().st_mode))
                if self._read_text(path, EDITABLE, single_link=single_link)[1] != raw:
                    raise UserError("Файл изменился. Прочитайте его заново перед правкой.")
                temporary.replace(self._path(path))
        return {
            "edited": file.relative_to(self.root).as_posix(),
            "revision": sha256(data).hexdigest(),
        }

    def analyze_csv(self, path, value_column="", group_by="") -> dict:
        data, _ = self._read_text(path, {".csv", ".tsv"})
        try:
            dialect = csv.Sniffer().sniff(data[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = "excel-tab" if Path(path).suffix.lower() == ".tsv" else "excel"
        reader = csv.DictReader(io.StringIO(data, newline=""), dialect=dialect)
        columns = reader.fieldnames or []
        if not columns or len(set(columns)) != len(columns) or len(columns) > 250:
            raise UserError("В таблице нужны уникальные заголовки, до 250 столбцов.")
        if any(key and key not in columns for key in (value_column, group_by)):
            raise UserError("Такого столбца нет. Сначала запросите список столбцов.")
        groups: dict[str, list] = {}
        # Keep both the largest integer part and the smallest accepted fraction exact.
        arithmetic = Context(prec=80)
        total = Decimal(0)
        numeric = count = 0
        sample = []
        for count, row in enumerate(reader, 1):
            if count > MAX_ROWS:
                raise UserError("Анализ поддерживает до 25 000 строк.")
            if count <= 4:
                sample.append({key[:100]: (row.get(key) or "")[:160] for key in columns[:30]})
            raw = (row.get(value_column) or "").strip() if value_column else ""
            number = None
            if len(raw) <= 36 and re.fullmatch(r"[+-]?\d+(?:[.,]\d+)?", raw):
                number = Decimal(raw.replace(",", "."))
                numeric += 1
                total = arithmetic.add(total, number)
            if group_by:
                group = (row.get(group_by) or "").strip()
                if group not in groups and len(groups) >= 100:
                    raise UserError("Выберите столбец, в котором не больше 100 групп.")
                values = groups.setdefault(group, [0, Decimal(0)])
                values[0] += 1
                if number is not None:
                    values[1] = arithmetic.add(values[1], number)
        result = {"columns": [name[:150] for name in columns], "rows": count, "sample": sample}
        if value_column:
            result.update(sum=str(total), numeric_rows=numeric, ignored_rows=count - numeric)
        if group_by:
            result["groups"] = [
                {"value": name[:160], "rows": rows, **({"sum": str(total)} if value_column else {})}
                for name, (rows, total) in groups.items()
            ]
        return result

    def save(self, name, content) -> dict:
        if not isinstance(name, str) or len(name) > 120 or "/" in name or "\\" in name:
            raise UserError("Укажите имя отчёта без папки.")
        if not isinstance(content, str) or not content.strip() or len(content) > 30_000:
            raise UserError("Отчёт должен содержать от 1 до 30 000 символов.")
        target = self._path(f"Результаты/{name}")
        if target.suffix.lower() not in REPORTS:
            raise UserError("Выберите формат отчёта .md, .txt или .json.")
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
        except FileExistsError:
            raise UserError("Отчёт с таким именем уже есть. Укажите другое имя.") from None
        return {"saved": target.relative_to(self.root).as_posix()}
