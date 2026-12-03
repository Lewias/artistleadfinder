"""The assistant in Telegram.

The bot on the account server stores what the linked chat wrote. While the app runs, the
bridge here takes those questions with the user's own session, asks the assistant (the
same chat the «Ассистент» section shows) and writes the answer back; the bot sends it to
the chat. Selected actions proposed in Telegram can be reviewed in the linked private chat;
execution and all stale-action checks remain in the desktop app.

`TelegramService` is what the interface calls: the link state, a one-time code, unlink.
"""

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from uuid import uuid4

from ..account.client import OfflineError
from ..errors import UserError

log = logging.getLogger(__name__)

POLL_SECONDS = 4
# How often an account without a linked chat is checked for one.
LINK_CHECK_SECONDS = 60
# After «Подключить Telegram» the link is looked for at every round, for the code's life.
CODE_SECONDS = 15 * 60
ANSWER_TIMEOUT = 10 * 60
NEW_CHAT = "/new"
REVIEW_SECONDS = 15 * 60
REVIEW_TEXT_LIMIT = 3500
LOCAL_REVIEW = "Запрос ждёт подтверждения в чате ArtistLeadFinder."
REMOTE_REVIEW = "Проверьте карточку ниже. Она действует 15 минут."
STALE_REVIEW = "Карточка устарела. Проверьте задачу в ArtistLeadFinder."


@dataclass(frozen=True)
class Review:
    id: str
    preview: str
    task: int | None
    target: str | int


def review_preview(approval):
    """Only complete, explicitly shareable effects; no local commands, files or settings."""
    name, params = approval["tool"], approval["params"]
    if name == "schedule_task" and params.keys() == {"when", "instruction"}:
        return f"Запланировать поручение: {params['when']}\n\n{params['instruction']}"
    if name == "cancel_scheduled_task" and params.keys() == {"id"}:
        return f"Отменить запланированное поручение {params['id']}"
    if name == "propose_parser_schedule" and params.keys() == {"account", "target", "when"}:
        return (f"Отложенный запуск парсера Instagram\nАккаунт: {params['account']}"
                f"\nЦель: {params['target']} лидов\nВремя: {params['when']}"
                " (Nm — минуты после подтверждения)")
    if name == "propose_parser_start" and params.keys() == {"account", "target"}:
        return (f"Запустить парсер Instagram\nАккаунт: {params['account']}"
                f"\nЦель: {params['target']} лидов")
    if name == "send_imessage" and not params.get("attachments"):
        route = "через Mac" if params["route"] == "mac" else "в очередь iPhone"
        return (f"iMessage · {route}\nКому: {params['recipient']} ({params['handle']})"
                f"\n\n{params['text']}")
    if name == "instagram_reply":
        return (f"Instagram Direct · {params['account']}\nКому: @{params['username']}"
                f"\n\n{params['text']}")
    if name == "propose_crm_contact":
        if params.keys() - {"crm", "name", "channels", "notes"}:
            return None
        return "Создать контакт CRM\n" + json.dumps(params, ensure_ascii=False, indent=2)
    if name == "propose_app_action" and params.get("method") in {"crm.save", "threads.post_save"}:
        allowed = {"crm", "name", "channels", "notes"} if params["method"] == "crm.save" else {
            "text", "account_id",
        }
        if params["params"].keys() - allowed:
            return None
        return (f"{params['method']}\n"
                + json.dumps(params["params"], ensure_ascii=False, indent=2))
    return None


class TelegramService:
    def __init__(self, account, clock: Callable[[], float] = time.monotonic):
        self.account = account
        self.clock = clock
        # Until when the bridge should look for a fresh link at every round.
        self.expect_link_until = 0.0

    def call(self, method: str, params: dict):
        actions = {
            "telegram.state": self.state,
            "telegram.link": self.link,
            "telegram.unlink": self.unlink,
        }
        if method not in actions:
            raise UserError("Неизвестное действие.")
        if not self.account.configured:
            raise UserError("Telegram-бот работает через сервер аккаунтов.")
        return actions[method](params)

    @property
    def client(self):
        return self.account.client

    def state(self, params: dict | None = None) -> dict:
        return self.client.rpc("tg_status", {}, self.account.token()) or {"linked": False}

    def link(self, params: dict | None = None) -> dict:
        """A one-time code for `/start <code>`; with the bot's name, a link that sends it."""
        started = self.client.rpc("tg_link_start", {}, self.account.token()) or {}
        bot = started.get("bot") or ""
        if not bot:
            raise UserError("Telegram-бот на сервере ещё не запущен.")
        self.expect_link_until = self.clock() + CODE_SECONDS
        return {**started, "url": f"https://t.me/{bot}?start={started['code']}"}

    def unlink(self, params: dict | None = None) -> dict:
        self.client.rpc("tg_unlink", {}, self.account.token())
        return self.state()


def plain(text: str) -> str:
    """The assistant's Markdown as text a Telegram message shows without markup."""
    text = re.sub(r"(?m)^#{1,6}\s+", "", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    return re.sub(r"(?m)^(\s*)[*-]\s+", r"\1• ", text).strip()


class TelegramBridge:
    def __init__(
        self,
        account,
        assistant,
        service: TelegramService,
        interval: float = POLL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.account = account
        self.assistant = assistant
        self.service = service
        self.interval = interval
        self.clock = clock
        self.linked = False
        self.link_checked: float | None = None
        # Answers the server did not take (no connection): sent again at the next round.
        self.unsent: list[tuple[int, str, list[Review], int, str | None]] = []
        self.client_id = str(uuid4())
        self.reviews: dict[str, tuple[int, int, float, Review]] = {}
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    # ---------- lifecycle ----------

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, name="telegram-bridge", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()

    def _loop(self) -> None:
        while not self.stopping.wait(self.interval):
            try:
                self.run_once()
            except Exception as error:  # noqa: BLE001 - the next round tries again
                log.warning("telegram_bridge_failed", extra={"error_type": type(error).__name__})

    # ---------- one round ----------

    def _is_linked(self, token: str) -> bool:
        now = self.clock()
        fresh = self.link_checked is not None and now - self.link_checked < LINK_CHECK_SECONDS
        if fresh and (self.linked or now >= self.service.expect_link_until):
            return self.linked
        status = self.account.client.rpc("tg_status", {}, token) or {}
        self.linked, self.link_checked = bool(status.get("linked")), now
        return self.linked

    def run_once(self) -> int:
        """Takes the waiting questions and answers them; how many were answered."""
        account = self.account
        # Every active account has the assistant, as in the interface.
        if not account.ready or account.doubtful:
            return 0
        try:
            token = account.token()
            self._flush(token)
            if not self._is_linked(token):
                return 0
            self._take_reviews(token)
            rows = account.client.rpc("tg_requests_take", {}, token) or []
        except OfflineError:
            account.note_offline()
            return 0
        except UserError:
            # Unlinked or refused meanwhile: look at the link again before the next take.
            self.link_checked = None
            return 0
        for row in sorted(rows, key=lambda item: item["request_id"]):
            if self.stopping.is_set():
                break
            text, reviews, conversation = self.answer(str(row["question"]))
            self.unsent.append((int(row["request_id"]), text, reviews, conversation, None))
            try:
                self._flush(account.token())
            except OfflineError:
                account.note_offline()
            except UserError:
                pass
        return len(rows)

    def _flush(self, token: str) -> None:
        while self.unsent:
            request_id, text, reviews, conversation, after = self.unsent[0]
            published = False
            if reviews or after:
                shown = text
                if reviews:
                    shown = text.replace(LOCAL_REVIEW, "").strip()
                    shown = "\n\n".join(part for part in (shown, REMOTE_REVIEW) if part)
                try:
                    published = self.account.client.rpc("tg_review_publish", {
                        "p_id": request_id, "p_client": self.client_id,
                        "p_answer": shown,
                        "p_reviews": [{"id": r.id, "preview": r.preview} for r in reviews],
                        "p_after": after,
                    }, token) is True
                except OfflineError:
                    raise
                except UserError:
                    # A desktop talking to a server not yet upgraded can still answer.
                    pass
            if published:
                for review in reviews:
                    self.reviews[review.id] = (
                        request_id, conversation, self.clock() + REVIEW_SECONDS, review,
                    )
            elif after is None:
                self.account.client.rpc(
                    "tg_request_answer", {"p_id": request_id, "p_answer": text}, token
                )
            self.unsent.pop(0)

    def _take_reviews(self, token: str) -> None:
        self.reviews = {key: item for key, item in self.reviews.items() if item[2] > self.clock()}
        if not self.reviews:
            return
        rows = self.account.client.rpc("tg_reviews_take", {"p_client": self.client_id}, token) or []
        for row in rows:
            if self.stopping.is_set():
                return
            key, approved = row["review_id"], row["approved"]
            entry = self.reviews.pop(key, None)
            if entry is None or type(approved) is not bool:
                continue
            request_id, conversation, expires, review = entry
            result, cards = (STALE_REVIEW, []) if self.clock() >= expires else self._decide(
                conversation, review, approved,
            )
            self.unsent.append((request_id, result, cards, conversation, key))
        self._flush(token)

    # ---------- the assistant ----------

    @staticmethod
    def _cards(state, last_action, previous_approval=None):
        task = state["agent"]["task"] or {}
        approval = task.get("approval")
        cards: list[Review] = []
        if approval and approval["id"] != previous_approval:
            preview = review_preview(approval)
            if preview and len(preview.encode("utf-16-le")) <= 2 * REVIEW_TEXT_LIMIT:
                cards.append(Review(str(uuid4()), preview, task["id"], approval["id"]))
        for action in state["actions"]:
            if action["status"] != "pending" or action["id"] <= last_action:
                continue
            data = action.get("threads_review") or action.get("warmup_review")
            if not data:
                continue
            preview = action["summary"] + "\n" + json.dumps(data, ensure_ascii=False, indent=2)
            if len(preview.encode("utf-16-le")) <= 2 * REVIEW_TEXT_LIMIT:
                cards.append(Review(str(uuid4()), preview, None, action["id"]))
        return cards[:5]

    @staticmethod
    def _last_action(state):
        return max((item["id"] for item in state["actions"]), default=0)

    def _decide(self, conversation, review, approved):
        assistant = self.assistant
        with assistant.lock:
            if assistant.conversation() != conversation or assistant.running():
                return STALE_REVIEW, []
            before = assistant.state({})
            try:
                if review.task is None:
                    if not approved:
                        assistant.action_reject({"id": review.target})
                        return "Действие отклонено.", []
                    result = assistant.action_run({"id": review.target})
                    action = next((r for r in result["actions"] if r["id"] == review.target), {})
                    return action.get("result") or "Проверьте результат в ArtistLeadFinder.", []
                assistant.task_approval({
                    "id": review.task, "approval_id": review.target, "approved": approved,
                })
                thread = assistant.thread
            except UserError as error:
                return str(error), []
        if (state := self._wait(thread, conversation)) is None:
            return "Решение принято. Проверьте продолжение в ArtistLeadFinder.", []
        cards = self._cards(state, self._last_action(before), previous_approval=review.target)
        prefix = "Подтверждение принято." if approved else "Действие отклонено."
        return prefix + "\n\n" + self._compose(state, {a["id"] for a in before["actions"]}), cards

    def _wait(self, thread, conversation):
        thread.join(ANSWER_TIMEOUT)
        assistant = self.assistant
        if thread.is_alive():
            assistant.stopping.set()
            thread.join(30)
            return None
        with assistant.lock:
            if assistant.thread is thread and assistant.conversation() == conversation:
                return assistant.state({})
        return None

    def answer(self, question: str) -> tuple[str, list[Review], int]:
        assistant = self.assistant
        # A question asked in the app's own chat finishes first.
        running = assistant.thread
        if running is not None and running.is_alive():
            running.join(ANSWER_TIMEOUT)
        with assistant.lock:
            conversation = assistant.conversation()
            try:
                if question == NEW_CHAT:
                    assistant.new_chat({})
                    return "Начат новый чат: прошлый разговор очищен.", [], conversation
                before = assistant.state({})
                prior = before["agent"]["task"] or {}
                assistant.ask({"text": question})
                thread = assistant.thread
            except UserError as error:
                return str(error), [], conversation
        state = self._wait(thread, conversation)
        if state is None:
            return "Ответ не получен. Проверьте чат в ArtistLeadFinder.", [], conversation
        task = state["agent"]["task"] or {}
        cards = []
        if task.get("id") != prior.get("id"):
            cards = self._cards(state, self._last_action(before))
        text = self._compose(state, {item["id"] for item in before["actions"]})
        return text, cards, conversation

    @staticmethod
    def _compose(state: dict, known_actions: set[int]) -> str:
        """What the assistant said since the last question, as one Telegram message."""
        items = state["items"]
        last = max((i for i, item in enumerate(items) if item["kind"] == "user"), default=-1)
        turn = items[last + 1 :]
        parts = [plain(item["text"]) for item in turn if item["kind"] == "assistant"]
        proposed = [
            action["summary"]
            for action in state["actions"]
            if action["status"] == "pending" and action["id"] not in known_actions
        ]
        if proposed:
            parts.append(
                "Запросы ждут подтверждения в ArtistLeadFinder:\n"
                + "\n".join(f"• {summary}" for summary in proposed)
            )
        task = (state.get("agent") or {}).get("task") or {}
        error = state["error"] or task.get("error")
        if error:
            parts.append(f"⚠️ {error}")
        if task.get("approval") or task.get("command"):
            parts.append(LOCAL_REVIEW)
        elif task.get("status") == "waiting" and task.get("waiting_kind"):
            kind = "рассылки" if task["waiting_kind"] == "outreach" else "поиска"
            parts.append(f"Жду завершения {kind} №{task['waiting_for']}.")
        return "\n\n".join(part for part in parts if part) or "Ассистент ничего не ответил."
