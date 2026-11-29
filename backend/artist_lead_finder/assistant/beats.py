"""Discover audio files in a folder explicitly shared with the assistant."""

import os
import re
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from ..errors import UserError

AUDIO = {".mp3", ".wav", ".flac", ".aif", ".aiff", ".m4a", ".aac", ".ogg", ".opus", ".wma"}
ABSOLUTE = r"(?:[a-zA-Z]:[\\/]|\\\\|/)"
QUOTED = re.compile(r'"([^"\r\n]+)"|«([^»\r\n]+)»|' + r"\x60([^\x60\r\n]+)\x60")
AUDIO_REQUEST = re.compile(
    r"\b(?:бит(?:а|у|ом|е|ы|ов|ам|ами|ах)?|beats?|аудио\w*|mp3|wav|фонотек\w*)\b", re.I
)
PATH_MENTION = re.compile(r"(?<![\w:/\\])(" + ABSOLUTE + r"[^\r\n]+)\s*$")
BPM = re.compile(r"(?<![a-z0-9])(?:(\d{2,3})[ _-]*bpm|bpm[ _:-]*(\d{2,3}))(?![a-z0-9])", re.I)
KEY = re.compile(r"(?<![a-z0-9])([a-g])([#♯b♭]?)[ _-]?(major|minor|maj|min|m)(?![a-z0-9])", re.I)


def folder_from_message(text: str) -> str | None:
    """Accept a pasted path, or an explicit path in a request about audio."""
    text = text.strip()
    whole = QUOTED.fullmatch(text)
    if whole:
        text = next(part for part in whole.groups() if part is not None)
    if re.match(ABSOLUTE, text) and "\n" not in text and "\r" not in text:
        return text
    if not AUDIO_REQUEST.search(text):
        return None
    quoted_paths = [
        part
        for match in QUOTED.finditer(text)
        for part in match.groups()
        if part is not None and re.match(ABSOLUTE, part)
    ]
    if len(quoted_paths) > 1:
        raise UserError("Укажите путь к одной папке с битами.")
    if quoted_paths:
        return quoted_paths[0]
    found = PATH_MENTION.search(text)
    return found.group(1).strip() if found else None


def _key(match: re.Match) -> str:
    note, accidental, mode = match.groups()
    return (
        note.upper()
        + accidental.lower().replace("♯", "#").replace("♭", "b")
        + ("maj" if mode.casefold().startswith("maj") else "min")
    )


def scan_beats(
    root: Path,
    *,
    query: str = "",
    bpm_min: int | None = None,
    bpm_max: int | None = None,
    key: str = "",
    offset: int = 0,
    limit: int = 30,
    cancelled: Callable[[], bool] = lambda: False,
) -> dict:
    if not isinstance(query, str) or len(query) > 200 or not isinstance(key, str):
        raise UserError("Укажите короткий поисковой запрос и тональность текстом.")
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 80:
        raise UserError("Размер страницы должен быть от 1 до 80, смещение — от 0.")
    low = 1 if bpm_min is None else bpm_min
    high = 999 if bpm_max is None else bpm_max
    if type(low) is not int or type(high) is not int or not 1 <= low <= high <= 999:
        raise UserError("Укажите диапазон BPM от 1 до 999.")
    selected_key = KEY.fullmatch(key.strip()) if key else None
    if key and selected_key is None:
        raise UserError("Укажите тональность, например F#min или Cmaj.")
    wanted_key = _key(selected_key) if selected_key else None
    words = query.casefold().split()
    counts: Counter[str] = Counter()
    matches = skipped = 0
    entries = []
    pending = [root]

    while pending:
        if cancelled():
            raise UserError("Поиск битов остановлен.")
        folder = pending.pop()
        try:
            if folder != root and (
                folder.is_symlink() or folder.is_junction() or folder.resolve() != folder
            ):
                continue
            with os.scandir(folder) as children:
                children = sorted(children, key=lambda entry: (entry.name.casefold(), entry.name))
        except OSError as error:
            if folder == root:
                raise UserError("Не удалось прочитать папку с битами.") from error
            skipped += 1
            continue

        directories = []
        for entry in children:
            if cancelled():
                raise UserError("Поиск битов остановлен.")
            if entry.name.startswith(".") or entry.is_symlink():
                continue
            path = Path(entry.path)
            if entry.is_dir(follow_symlinks=False):
                if not path.is_junction():
                    directories.append(path)
                continue
            suffix = path.suffix.casefold()
            if suffix not in AUDIO or not entry.is_file(follow_symlinks=False):
                continue
            format_name = suffix[1:]
            counts[format_name] += 1
            relative = path.relative_to(root).as_posix()
            if any(word not in relative.casefold() for word in words):
                continue
            bpm_match = BPM.search(path.stem)
            bpm = int(bpm_match.group(1) or bpm_match.group(2)) if bpm_match else None
            key_match = KEY.search(path.stem)
            musical_key = _key(key_match) if key_match else None
            if wanted_key and musical_key != wanted_key:
                continue
            if (bpm_min is not None or bpm_max is not None) and (
                bpm is None or not low <= bpm <= high
            ):
                continue
            if offset <= matches < offset + limit:
                entries.append(
                    {"path": relative, "format": format_name, "bpm": bpm, "key": musical_key}
                )
            matches += 1
        pending.extend(reversed(directories))

    return {
        "total": counts.total(),
        "formats": dict(counts),
        "matches": matches,
        "files": entries,
        "next_offset": offset + limit if offset + limit < matches else None,
        "skipped_folders": skipped,
        "metadata_source": "filename",
    }
