"""Recognize one explicitly addressed send command in the current user message."""

import re
from dataclasses import dataclass

COMMAND = re.compile(
    r"^\s*(?:пожалуйста[,\s]+)?"
    r"(?:ответь(?:те)?|отправь(?:те)?(?: сообщение)?|reply to)"
    r"\s+@((?a:[a-z0-9_.]{1,30}))(?=$|[\s,!?;:])",
    re.I,
)
DRAFT = re.compile(
    r"\b(?:черновик\w*|не отправляй\w*|не отправлять|сначала покажи|"
    r"draft|do not send|don't send|show me first)\b",
    re.I,
)
VERBATIM = re.compile(r"(?:^:|\bдословно\s*:)\s*(.+?)\s*$", re.I | re.S)


@dataclass(frozen=True)
class ReplyIntent:
    username: str
    text: str | None


def reply_intent(text: str) -> ReplyIntent | None:
    match = COMMAND.match(text)
    if not match:
        return None
    tail = text[match.end() :]
    exact = VERBATIM.search(tail)
    exact_text = exact.group(1) if exact else None
    quoted = bool(exact_text and (exact_text[0], exact_text[-1]) in (("«", "»"), ('"', '"')))
    instructions = tail[: exact.start()] if exact and quoted else tail
    if DRAFT.search(instructions):
        return None
    if quoted:
        exact_text = exact_text[1:-1]
    return ReplyIntent(match.group(1).lower(), exact_text)


def named_profile(request: str, name: str) -> bool:
    qualifier = r"(?:профил(?:е|я)|аккаунт(?:е|а)|profile)\s+[\"«]?"
    return bool(re.search(qualifier + re.escape(name) + r"(?!\w)", request, re.I))
