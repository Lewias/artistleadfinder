"""Files explicitly shared with the assistant. Reports are created as new files."""

import csv
import io
import re
from decimal import Context, Decimal
from itertools import islice
from pathlib import Path

from ..errors import UserError
from .beats import AUDIO, scan_beats

READABLE = {".txt", ".md", ".csv", ".tsv", ".json", ".log"}
REPORTS = {".txt", ".md", ".json"}
MAX_BYTES = 2_000_000
MAX_ROWS = 25_000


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
            if entry.is_dir() or (entry.is_file() and entry.suffix.lower() in READABLE | AUDIO):
                files.append(
                    {"path": entry.relative_to(self.root).as_posix(), "directory": entry.is_dir()}
                )
        return {
            "folder": self.root.name or self.root.anchor,
            "files": sorted(files, key=lambda item: item["path"].casefold())[:80],
            "truncated": len(files) > 80 or len(scanned) > 300,
        }

    def beats(self, *, cancelled, **filters) -> dict:
        result = scan_beats(self._path("."), cancelled=cancelled, **filters)
        return {"folder": self.root.name or self.root.anchor, **result}

    def _text(self, path, allowed) -> str:
        file = self._path(path)
        if file.suffix.lower() not in allowed or not file.is_file():
            raise UserError("Файл не найден или его формат не поддерживается.")
        with file.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise UserError("Файл должен быть не больше 2 МБ.")
        if b"\x00" in raw:
            raise UserError("Файл должен быть текстовым в UTF-8.")
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise UserError("Сохраните файл в UTF-8.") from None

    def read(self, path, start_line=1) -> dict:
        if type(start_line) is not int or start_line < 1:
            raise UserError("Номер строки должен быть положительным целым числом.")
        lines = self._text(path, READABLE).splitlines()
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
        }

    def analyze_csv(self, path, value_column="", group_by="") -> dict:
        data = self._text(path, {".csv", ".tsv"})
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
