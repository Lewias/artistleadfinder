"""The assistant as the operator of the app: «Рассылка», the parser, settings.

Reading runs at once: phones and emails found in Direct replies, the state of «Рассылка»
and of the parser, the sources, the logs, the settings, a look at the page open in an
account's window. Actions run immediately through the app's own checks when requested
by the user. Tool names retain the propose_ prefix for stored conversation compatibility.

The parser is driven by the shell, not by the core: a start is put in a small queue the
shell takes (`assistant.shell_next_internal`), opens the window and starts the usual run.
"""

import json
import logging
import re
import uuid
from collections import deque
from datetime import datetime
from typing import Any

from sqlalchemy import select

from ..errors import UserError
from ..models import Setting
from .app_tools import ToolError, _schema, compact

log = logging.getLogger(__name__)

TASK_PREFIX = "assistant.schedule."


def scheduled_time(when):
    when = str(when or "").strip()
    now = datetime.now().astimezone()
    try:
        if match := re.fullmatch(r"([1-9][0-9]{0,6})m", when):
            due = datetime.fromtimestamp(now.timestamp() + int(match[1]) * 60).astimezone()
        else:
            if not re.search(r"[T ]\d\d:\d\d", when):
                raise ValueError
            due = datetime.fromisoformat(when).astimezone()
    except (ValueError, OverflowError, OSError):
        raise ToolError("Укажи дату и время или задержку в минутах (30m).") from None
    if due <= now:
        raise ToolError("Время запуска уже прошло.")
    return due


RUN_OPEN = ("running", "paused")
SCHEDULE_PREFIX = "assistant.parser.schedule."
STRINGS = {"type": "array", "items": {"type": "string"}}

# The page as a person would describe it: where it is, what can be pressed, is it a login.
LOOK = """() => ({url:location.href,title:document.title,
links:[...document.querySelectorAll('a[href]')]
  .map(a=>({text:(a.innerText||a.getAttribute('aria-label')||'').trim().slice(0,80),
    href:a.getAttribute('href')})).filter(a=>a.text).slice(0,50),
buttons:[...document.querySelectorAll('button,[role=button]')]
  .map(b=>(b.innerText||b.getAttribute('aria-label')||'').trim()).filter(Boolean).slice(0,60),
composer:document.querySelectorAll('[role=textbox],textarea').length,
login:!!document.querySelector('input[name=username]'),
dialogs:[...document.querySelectorAll('[role=dialog]')].map(d=>(d.innerText||'').slice(0,500))})"""

OPERATOR_TOOLS = [
    {
        "name": "browser_account_create",
        "description": "Создать браузерный профиль аккаунта Instagram. name — уникальное имя; "
        "proxy_json — пустая строка без прокси или JSON {scheme: http/socks5, host, port, "
        "username?, password?}. Это профиль в приложении, вход в Instagram пользователь "
        "выполняет вручную. Не выдумывай адреса и данные авторизации прокси.",
        "strict": True,
        "input_schema": _schema({"name": {"type": "string"}, "proxy_json": {"type": "string"}}),
    },
    {
        "name": "browser_account_proxy",
        "description": "Сменить прокси браузерного аккаунта. account — имя из accounts; "
        "proxy_json — JSON {scheme: http/socks5, host, port, username?, password?} или null "
        "для отключения. Неуказанный пароль сохраняется при том же username. Открытый "
        "браузер переоткроется; у занятого аккаунта сначала нужно завершить работу.",
        "strict": True,
        "input_schema": _schema({"account": {"type": "string"}, "proxy_json": {"type": "string"}}),
    },
    {
        "name": "direct_findings",
        "description": "Телефоны и почты, найденные в ответах Direct, которые ещё не разобраны.",
        "strict": True,
        "input_schema": _schema({}),
    },
    {
        "name": "outreach_status",
        "description": "«Рассылка» Instagram: идёт ли, сколько в списке и в каких статусах, "
        "аккаунты-отправители (состояние, отправлено за 24 ч, лимит), последние кампании.",
        "strict": True,
        "input_schema": _schema({}),
    },
    {
        "name": "parser_status",
        "description": "Парсер по аккаунтам: цель, найдено, текущий запуск и его стадия; "
        "«Найти и написать», «Автоведение» и ответы оболочки на запуски от ассистента.",
        "strict": True,
        "input_schema": _schema({}),
    },
    {
        "name": "parser_sources",
        "description": "Источники парсера: сколько всего и включено, по каждому — статус и "
        "сколько лидов он дал.",
        "strict": True,
        "input_schema": _schema({}),
    },
    {
        "name": "parser_log",
        "description": "Журнал парсера: decisions — почему профили взяты или пропущены, "
        "events — события запусков.",
        "strict": True,
        "input_schema": _schema(
            {
                "kind": {"type": "string", "enum": ["decisions", "events"]},
                "limit": {"type": "integer"},
            }
        ),
    },
    {
        "name": "app_settings",
        "description": "Настройки приложения: лимиты и паузы рассылки, парсера и чтения Direct.",
        "strict": True,
        "input_schema": _schema({}),
    },
    {
        "name": "window_look",
        "description": "Что открыто в окне аккаунта: адрес, кнопки, ссылки, диалоги, есть ли "
        "форма входа. username не пустой — сначала открыть этот профиль Instagram в окне. "
        "Окно должно быть открыто.",
        "strict": True,
        "input_schema": _schema({"account": {"type": "string"}, "username": {"type": "string"}}),
    },
    {
        "name": "propose_outreach",
        "description": "Сразу запустить «Рассылку» по списку (start) или остановить её "
        "(stop: неотправленные снимаются, список остаётся).",
        "strict": True,
        "input_schema": _schema({"action": {"type": "string", "enum": ["start", "stop"]}}),
    },
    {
        "name": "propose_outreach_senders",
        "description": "Сразу изменить набор аккаунтов-отправителей «Рассылки» (имена аккаунтов).",
        "strict": True,
        "input_schema": _schema({"accounts": STRINGS}),
    },
    {
        "name": "propose_campaign_control",
        "description": "Сразу поставить кампанию рассылки на паузу, продолжить или "
        "отменить (id из outreach_status).",
        "strict": True,
        "input_schema": _schema(
            {
                "campaign_id": {"type": "integer"},
                "action": {"type": "string", "enum": ["pause", "resume", "cancel"]},
            }
        ),
    },
    {
        "name": "propose_sender_status",
        "description": "Сразу изменить состояние аккаунта для рассылки: active (вернуть в работу), "
        "paused, disabled.",
        "strict": True,
        "input_schema": _schema(
            {
                "account": {"type": "string"},
                "status": {"type": "string", "enum": ["active", "paused", "disabled"]},
            }
        ),
    },
    {
        "name": "propose_settings",
        "description": "Сразу изменить настройки: changes_json — JSON-объект "
        "{ключ: значение} с ключами из app_settings.",
        "strict": True,
        "input_schema": _schema({"changes_json": {"type": "string"}}),
    },
    {
        "name": "propose_parser_sources",
        "description": "Сразу добавить источники парсера (add: ссылки или @ники "
        "Instagram), включить (enable) или выключить (disable) существующие.",
        "strict": True,
        "input_schema": _schema(
            {"action": {"type": "string", "enum": ["add", "enable", "disable"]}, "urls": STRINGS}
        ),
    },
    {
        "name": "schedule_task",
        "description": "Запланировать любое разовое поручение Jarvis. instruction — полное "
        "самостоятельное поручение с целью и параметрами без указания задержки. "
        "when — ISO дата и время либо Nm (минуты после подтверждения).",
        "strict": True,
        "input_schema": _schema({"instruction": {"type": "string"}, "when": {"type": "string"}}),
    },
    {
        "name": "scheduled_tasks",
        "description": "Посмотреть местное время и запланированные поручения Jarvis.",
        "strict": True, "input_schema": _schema({}),
    },
    {
        "name": "cancel_scheduled_task",
        "description": "Отменить ожидающее поручение по id из scheduled_tasks.",
        "strict": True, "input_schema": _schema({"id": {"type": "string"}}),
    },
    {
        "name": "propose_parser_schedule",
        "description": "Отложить один запуск парсера. when: через N минут — строка 'Nm', "
        "или дата и время ISO 8601 (без смещения — местное время ПК из parser_status). "
        "При закрытом приложении запуск обработается после открытия. "
        "Если время не указано для отложенного запуска, уточни его.",
        "strict": True,
        "input_schema": _schema({
            "account": {"type": "string"}, "target": {"type": "integer"},
            "when": {"type": "string"},
        }),
    },
    {
        "name": "propose_parser_start",
        "description": "Без подтверждения запустить парсер на аккаунте: найти target новых лидов. "
        "Окно аккаунта откроется само.",
        "strict": True,
        "input_schema": _schema({"account": {"type": "string"}, "target": {"type": "integer"}}),
    },
    {
        "name": "propose_parser_control",
        "description": "Без подтверждения поставить парсер на аккаунте на паузу, продолжить "
        "или отменить.",
        "strict": True,
        "input_schema": _schema(
            {
                "account": {"type": "string"},
                "action": {"type": "string", "enum": ["pause", "resume", "cancel"]},
            }
        ),
    },
    {
        "name": "propose_account_delete",
        "description": "Сразу удалить аккаунт Instagram из приложения вместе с его входом "
        "(окно закроется). Необратимо.",
        "strict": True,
        "input_schema": _schema({"account": {"type": "string"}}),
    },
    {
        "name": "propose_duty",
        "description": "Сразу включить или выключить «Автоведение»: раз в 5 минут "
        "приложение само держит лимиты рассылки, запускает «Рассылку», когда в списке есть "
        "новые, и парсер на аккаунте parser, пока новых в списке меньше queue_target. "
        "senders — аккаунты-отправители.",
        "strict": True,
        "input_schema": _schema(
            {
                "enabled": {"type": "boolean"},
                "parser": {"type": "string"},
                "senders": STRINGS,
                "daily_limit_per_sender": {"type": "integer"},
                "send_interval_seconds": {"type": "integer"},
                "queue_target": {"type": "integer"},
            }
        ),
    },
]
OPERATOR_LABELS = {
    "schedule_task": "Планирую поручение",
    "scheduled_tasks": "Проверяю расписание",
    "cancel_scheduled_task": "Отменяю поручение",
    "browser_account_create": "Создаю браузерный аккаунт",
    "browser_account_proxy": "Меняю прокси аккаунта",
    "direct_findings": "Смотрю находки из Direct",
    "outreach_status": "Смотрю рассылку",
    "parser_status": "Смотрю парсер",
    "parser_sources": "Смотрю источники",
    "parser_log": "Смотрю журнал парсера",
    "app_settings": "Смотрю настройки",
    "window_look": "Смотрю окно аккаунта",
    "propose_outreach": "Управляю рассылкой",
    "propose_outreach_senders": "Меняю отправителей",
    "propose_campaign_control": "Управляю кампанией",
    "propose_sender_status": "Меняю состояние аккаунта",
    "propose_settings": "Меняю настройки",
    "propose_parser_sources": "Меняю источники",
    "propose_parser_start": "Запускаю парсер",
    "propose_parser_schedule": "Планирую запуск парсера",
    "propose_parser_control": "Управляю парсером",
    "propose_account_delete": "Удаляю аккаунт",
    "propose_duty": "Управляю «Автоведением»",
}
VERBS = {"pause": "пауза", "resume": "продолжить", "cancel": "отменить"}
SENDER_STATES = {"active": "в работе", "paused": "на паузе", "disabled": "выключен"}


def source_url(value: object) -> str:
    """A profile link, an @name or a bare name as the parser's source address."""
    from ..browser_capture import profile_url

    raw = str(value or "").strip()
    if raw.startswith(("instagram.com/", "www.instagram.com/")):
        raw = "https://" + raw
    elif "/" not in raw:
        raw = "@" + raw.lstrip("@")
    try:
        return profile_url(raw)
    except ValueError:
        raise ToolError(f"Не похоже на профиль Instagram: {str(value)[:80]}") from None


def run_of(account: dict) -> dict:
    """The account's parser run that is still open; an interrupted one is not."""
    run = account.get("run") or {}
    return run if run.get("status") in RUN_OPEN and run.get("stage") != "interrupted" else {}


class OperatorTools:
    """Mixed into AssistantService next to AppTools (`core`, `_profiles`, `_propose`)."""

    core: Any
    duty: Any

    def _init_operator(self) -> None:
        # Parser starts waiting for the shell, and what the shell answered to the last ones.
        self.shell_requests: deque[dict] = deque()
        self.browser_open_waiters: dict = {}
        self.shell_notes: deque[dict] = deque(maxlen=10)
        self.browser_changes: dict[str, dict] = {}

    def _account(self, value: object) -> dict:
        wanted = " ".join(str(value or "").split()).lower()
        profiles = self._profiles()
        for profile in profiles:
            if wanted and wanted in (profile["id"], profile["name"].lower()):
                return profile
        names = ", ".join(profile["name"] for profile in profiles) or "аккаунтов нет"
        raise ToolError(f"Аккаунт не найден. Есть: {names}.")

    # ---------- the shell's queue ----------

    def request_scout(self, profile_id: str, target: int | None = None) -> None:
        with self.action_lock:
            self._request_scout(profile_id, target)

    def _request_scout(self, profile_id: str, target: int | None = None) -> None:
        """A parser run on the account, started by the shell at its next round."""
        accounts = {item["profile"]["id"]: item for item in self.core("scout.accounts", {})}
        if profile_id not in accounts:
            raise UserError("Аккаунт не найден.")
        if run_of(accounts[profile_id]):
            raise UserError("На этом аккаунте уже идёт парсинг.")
        if any(item["profile_id"] == profile_id for item in self.shell_requests):
            raise UserError("Запуск парсера на этом аккаунте уже ждёт очереди.")
        if target:
            self.core(
                "scout.account_target", {"profile_id": profile_id, "target": target, "reset": True}
            )
        self.shell_requests.append({"kind": "scout", "profile_id": profile_id})

    def shell_next(self, params: dict) -> dict | None:
        try:
            self.duty.tick()
        except Exception as error:  # noqa: BLE001 - the queue is served anyway
            log.warning("duty_failed", extra={"error_type": type(error).__name__})
        with self.action_lock:
            if not self.shell_requests:
                self._dispatch_scheduled_parser()
            return self.shell_requests.popleft() if self.shell_requests else None

    def _parser_schedules(self):
        with self.sessions() as session:
            return list(session.scalars(select(Setting.value).where(
                Setting.key.startswith(SCHEDULE_PREFIX)
            )))

    def _dispatch_scheduled_parser(self):
        now = datetime.now().timestamp()
        for item in sorted(self._parser_schedules(), key=lambda row: row["due"]):
            if item["due"] > now:
                break
            if not self._remove_parser_schedule(item["profile_id"]):
                continue
            try:
                self._request_scout(item["profile_id"], item["target"])
            except UserError as error:
                self.shell_notes.append({"account": item["account"], "result": str(error)})
            break

    def _remove_parser_schedule(self, profile_id):
        with self.sessions.begin() as session:
            row = session.get(Setting, SCHEDULE_PREFIX + profile_id)
            if row is None:
                return False
            session.delete(row)
            return True

    def shell_result(self, params: dict) -> dict:
        if request_id := params.get("request_id"):
            with self.action_lock:
                pending = self.browser_open_waiters.get(request_id)
                if pending:
                    ready, answer = pending
                    answer["error"] = params.get("error")
                    ready.set()
            return {"ok": bool(pending)}
        error = str(params.get("error") or "")[:300]
        self.shell_notes.append(
            {
                "account": self._names().get(str(params.get("profile_id")), ""),
                "result": error or "парсер запущен",
                "job_id": params.get("job_id"),
            }
        )
        self.duty.started(params.get("job_id"), error)
        return {"ok": True}

    def _names(self) -> dict[str, str]:
        return {profile["id"]: profile["name"] for profile in self._profiles()}

    # ---------- reading ----------

    def tool_direct_findings(self, params: dict) -> Any:
        state = self.core("inbox.state", {})
        return compact({"findings": state.get("findings") or [], "scan": state.get("scan")})

    def tool_outreach_status(self, params: dict) -> dict:
        work = self.core("outreach.workspace", {})
        names = self._names()
        statuses: dict[str, int] = {}
        for item in work.get("usernames") or []:
            statuses[item["status"]] = statuses.get(item["status"], 0) + 1
        settings = self.core("settings.get", {})
        return compact(
            {
                "running": work.get("running"),
                "list": {"total": len(work.get("usernames") or []), "by_status": statuses},
                "messages": len(work.get("messages") or []),
                "selected_senders": [names.get(key, key) for key in work.get("sender_ids") or []],
                "campaign": work.get("campaign"),
                "senders": [
                    {key: value for key, value in sender.items() if key != "id"}
                    for sender in self.core("outreach.senders", {})
                ],
                "limits": {
                    key: settings.get(key)
                    for key in ("outreach_daily_limit_per_sender", "outreach_send_interval_seconds")
                },
                "recent_campaigns": self.core("outreach.campaigns", {})[:5],
            }
        )

    def tool_parser_status(self, params: dict) -> dict:
        accounts = []
        for item in self.core("scout.accounts", {}):
            run = item.get("run") or {}
            accounts.append(
                {
                    "account": item["profile"]["name"],
                    "target": item.get("target"),
                    "found": item.get("found"),
                    "run": {
                        key: run.get(key)
                        for key in ("id", "status", "stage", "kind", "url", "wait_seconds")
                    }
                    if run
                    else None,
                }
            )
        return compact(
            {
                "accounts": accounts,
                "find_and_write": self.core("autopilot.state", {}),
                "duty": self.duty.view(self._names()),
                "waiting_for_shell": len(self.shell_requests),
                "local_time": datetime.now().astimezone().isoformat(timespec="seconds"),
                "scheduled": [
                    {key: item[key] for key in ("account", "target", "starts_at")}
                    for item in self._parser_schedules()
                ],
                "shell_answers": list(self.shell_notes),
            }
        )

    def tool_parser_sources(self, params: dict) -> dict:
        rows = self.core("scout.source_list", {})
        best = sorted(rows, key=lambda row: row.get("leads_found") or 0, reverse=True)[:40]
        return {
            "total": len(rows),
            "enabled": sum(1 for row in rows if row.get("enabled")),
            "sources": [compact(row) for row in best],
        }

    def tool_parser_log(self, params: dict) -> Any:
        limit = max(1, min(int(params.get("limit") or 25), 25))
        method = "scout.events" if params.get("kind") == "events" else "scout.decisions"
        return compact(self.core(method, {"limit": limit}))

    def tool_app_settings(self, params: dict) -> Any:
        return self.core("settings.get", {})

    def tool_window_look(self, params: dict) -> Any:
        from ..direct_message import USERNAME

        profile = self._account(params.get("account"))
        if not self.core("browser.runtime.is_open", {"id": profile["id"]})["open"]:
            raise ToolError("Окно этого аккаунта закрыто.")
        username = str(params.get("username") or "").strip().lstrip("@")
        if username:
            if not USERNAME.fullmatch(username):
                raise ToolError("Некорректный Instagram username.")
            self.core(
                "browser.runtime.navigate",
                {"id": profile["id"], "url": f"https://www.instagram.com/{username}/"},
            )
        return compact(self.core("browser.runtime.eval", {"id": profile["id"], "script": LOOK}))

    # ---------- proposals ----------

    @staticmethod
    def _proxy_params(value: object):
        try:
            proxy = json.loads(str(value)) if str(value or "").strip() else None
        except ValueError:
            raise ToolError("proxy_json: нужен JSON-объект или null.") from None
        if proxy is not None and not isinstance(proxy, dict):
            raise ToolError("proxy_json: нужен JSON-объект или null.")
        return proxy

    def _browser_change(self, kind: str, payload: dict, summary: str) -> dict:
        # Proxy credentials must not be copied into AssistantAction.params or summaries.
        token = uuid.uuid4().hex
        with self.action_lock:
            self.browser_changes[token] = payload
            try:
                return self._propose(kind, {"request_id": token}, summary)
            finally:
                self.browser_changes.pop(token, None)

    def tool_browser_account_create(self, params: dict) -> dict:
        from ..browser_sessions import validate_name

        try:
            name = validate_name(params.get("name") or "")
        except ValueError:
            raise ToolError("Задайте имя аккаунта длиной от 1 до 80 символов.") from None
        if any(p["name"].casefold() == name.casefold() for p in self._profiles()):
            raise ToolError("Аккаунт с таким именем уже есть. Выберите другое имя.")
        return self._browser_change(
            "browser_create", {"name": name, "proxy": self._proxy_params(params.get("proxy_json"))},
            f"Создать браузерный аккаунт «{name}»",
        )

    def tool_browser_account_proxy(self, params: dict) -> dict:
        profile = self._account(params.get("account"))
        return self._browser_change(
            "browser_proxy",
            {"id": profile["id"], "proxy": self._proxy_params(params.get("proxy_json"))},
            f"Сменить прокси аккаунта «{profile['name']}»",
        )

    def _execute_browser(self, kind: str, params: dict) -> str:
        from ..browser_idle import window_work
        from ..browser_sessions import validate_proxy

        payload = self.browser_changes.get(params.get("request_id"))
        if payload is None:
            raise UserError("Запрос устарел. Повторите команду в чате.")
        if kind == "browser_create":
            try:
                validate_proxy(payload["proxy"])
                profile = self.core("browser.create", payload)
            except ValueError:
                raise UserError("Проверьте адрес, порт и авторизацию прокси.") from None
            return (
                f"Аккаунт «{profile['name']}» создан. "
                "Войдите в Instagram вручную через «Браузер»."
            )
        current = next(
            (p for p in self.core("browser.list", {}) if p["id"] == payload["id"]), None
        )
        if current is None:
            raise UserError("Аккаунт удалён. Выберите существующий аккаунт.")
        previous = dict(current.get("proxy") or {})
        if previous.get("has_password"):
            previous["password"] = "validation-only"
        try:
            validate_proxy(payload["proxy"], previous)
        except ValueError:
            raise UserError("Проверьте адрес, порт и авторизацию прокси.") from None
        with self.sessions() as session:
            if window_work(session, payload["id"])[0]:
                raise UserError("Аккаунт занят. Остановите его задачи перед сменой прокси.")
        opened = self.core("browser.runtime.is_open", {"id": payload["id"]})["open"]
        if opened:
            self.core("browser.runtime.close", {"id": payload["id"]})
        self.core("browser.update", {**payload, "name": current["name"]})
        if opened:
            try:
                self.core("browser.runtime.open", {"id": payload["id"]})
            except Exception as error:
                log.warning(
                    "assistant_browser_reopen_failed", extra={"error_type": type(error).__name__}
                )
                return "Прокси сохранён. Окно не удалось открыть — откройте «Браузер» вручную."
        return f"Прокси аккаунта «{current['name']}» изменён."

    def tool_propose_outreach(self, params: dict) -> dict:
        start = params.get("action") == "start"
        if start:
            work = self.core("outreach.workspace", {})
            fresh = sum(1 for item in work.get("usernames") or [] if item["status"] == "new")
            summary = f"Запустить «Рассылку»: новых в списке {fresh}"
        else:
            summary = "Остановить «Рассылку» (неотправленные снимаются)"
        return self._propose("outreach", {"action": "start" if start else "stop"}, summary)

    def tool_propose_outreach_senders(self, params: dict) -> dict:
        profiles = [self._account(name) for name in params.get("accounts") or []]
        if not profiles:
            raise ToolError("Нужен хотя бы один аккаунт.")
        return self._propose(
            "outreach_senders",
            {"sender_ids": list(dict.fromkeys(profile["id"] for profile in profiles))},
            "Отправители «Рассылки»: " + ", ".join(profile["name"] for profile in profiles),
        )

    def tool_propose_campaign_control(self, params: dict) -> dict:
        action = params.get("action")
        if action not in VERBS:
            raise ToolError("action: pause, resume или cancel.")
        campaign = int(params.get("campaign_id") or 0)
        return self._propose(
            "campaign_control",
            {"id": campaign, "action": action},
            f"Кампания рассылки №{campaign}: {VERBS[action]}",
        )

    def tool_propose_sender_status(self, params: dict) -> dict:
        status = params.get("status")
        if status not in SENDER_STATES:
            raise ToolError("status: active, paused или disabled.")
        profile = self._account(params.get("account"))
        return self._propose(
            "sender_status",
            {"id": profile["id"], "status": status},
            f"Аккаунт «{profile['name']}» для рассылки: {SENDER_STATES[status]}",
        )

    def tool_propose_settings(self, params: dict) -> dict:
        try:
            changes = json.loads(str(params.get("changes_json") or ""))
        except ValueError:
            raise ToolError("changes_json: нужен JSON-объект.") from None
        current = self.core("settings.get", {})
        if not isinstance(changes, dict) or not changes or set(changes) - set(current):
            raise ToolError("Ключи должны быть из app_settings.")
        return self._propose(
            "settings",
            {"changes": changes},
            "Настройки: "
            + ", ".join(f"{key}: {current[key]} → {value}" for key, value in changes.items()),
        )

    def tool_propose_parser_sources(self, params: dict) -> dict:
        action = params.get("action")
        if action not in ("add", "enable", "disable"):
            raise ToolError("action: add, enable или disable.")
        urls = list(dict.fromkeys(map(source_url, params.get("urls") or [])))[:500]
        if not urls:
            raise ToolError("Нужен хотя бы один источник.")
        verb = {"add": "Добавить", "enable": "Включить", "disable": "Выключить"}[action]
        return self._propose(
            "parser_sources",
            {"action": action, "urls": urls},
            f"{verb} источники парсера: {len(urls)} — "
            + ", ".join(urls[:5])
            + (" …" if len(urls) > 5 else ""),
        )

    def tool_schedule_task(self, params):
        instruction = str(params.get("instruction") or "").strip()
        if not 1 <= len(instruction) <= 4000:
            raise ToolError("Поручение должно содержать от 1 до 4000 символов.")
        due = scheduled_time(params.get("when"))
        item = {"id": uuid.uuid4().hex, "instruction": instruction, "due": due.timestamp(),
                "starts_at": due.isoformat(timespec="seconds")}
        with self.sessions.begin() as session:
            workspace = self._setting(session, "assistant_task_workspace", None)
            session.add(Setting(key=TASK_PREFIX + item["id"],
                                value={**item, "workspace": workspace}))
        return item

    def tool_scheduled_tasks(self, params):
        with self.sessions() as session:
            rows = session.scalars(select(Setting.value).where(Setting.key.startswith(TASK_PREFIX)))
            items = list(rows)
        for plan in self._parser_schedules():
            items.append({
                **plan,
                "id": f"parser:{plan['profile_id']}:{plan['due']}",
                "instruction": f"Парсинг на {plan['target']} лидов · {plan['account']}",
            })
        return {"local_time": datetime.now().astimezone().isoformat(),
                "tasks": [{k: row[k] for k in ("id", "instruction", "starts_at")}
                          for row in sorted(items, key=lambda r: r["due"])]}

    def tool_cancel_scheduled_task(self, params):
        identifier = str(params.get("id"))
        with self.action_lock, self.sessions.begin() as session:
            if identifier.startswith("parser:"):
                profile, _, due = identifier[7:].rpartition(":")
                row = session.get(Setting, SCHEDULE_PREFIX + profile)
                if row and str(row.value["due"]) != due:
                    row = None
            else:
                row = session.get(Setting, TASK_PREFIX + identifier)
            if row is None:
                raise ToolError("Ожидающее поручение не найдено.")
            session.delete(row)
        return {"cancelled": True}

    def tool_propose_parser_schedule(self, params: dict) -> dict:
        profile = self._account(params.get("account"))
        target = params.get("target")
        if type(target) is not int or not 1 <= target <= 10000:
            raise ToolError("Цель: от 1 до 10000 лидов.")
        due = scheduled_time(params.get("when"))
        starts_at = due.isoformat(timespec="seconds")
        return self._propose("parser_schedule", {
            "profile_id": profile["id"], "account": profile["name"], "target": target,
            "due": due.timestamp(), "starts_at": starts_at,
        }, f"Запуск парсера на {profile['name']}: {target} лидов, {starts_at}")

    def tool_propose_parser_start(self, params: dict) -> dict:
        profile = self._account(params.get("account"))
        target = int(params.get("target") or 0)
        if not 1 <= target <= 10000:
            raise ToolError("target: от 1 до 10000 лидов.")
        return self._propose(
            "parser_start",
            {"profile_id": profile["id"], "target": target},
            f"Запустить парсер на «{profile['name']}»: найти {target} новых лидов",
        )

    def tool_propose_parser_control(self, params: dict) -> dict:
        action = params.get("action")
        if action not in VERBS:
            raise ToolError("action: pause, resume или cancel.")
        profile = self._account(params.get("account"))
        return self._propose(
            "parser_control",
            {"profile_id": profile["id"], "action": action},
            f"Парсер на «{profile['name']}»: {VERBS[action]}",
        )

    def tool_propose_account_delete(self, params: dict) -> dict:
        profile = self._account(params.get("account"))
        return self._propose(
            "account_delete",
            {"profile_id": profile["id"]},
            f"Удалить аккаунт «{profile['name']}» из приложения вместе с его входом",
        )

    def tool_propose_duty(self, params: dict) -> dict:
        if not params.get("enabled"):
            return self._propose("duty", {"enabled": False}, "Выключить «Автоведение»")
        parser = self._account(params.get("parser"))
        senders = [self._account(name) for name in params.get("senders") or []]
        try:
            config = self.duty.config(
                {
                    "enabled": True,
                    "parser_id": parser["id"],
                    "sender_ids": list(dict.fromkeys(sender["id"] for sender in senders)),
                    "daily_limit_per_sender": params.get("daily_limit_per_sender"),
                    "send_interval_seconds": params.get("send_interval_seconds"),
                    "queue_target": params.get("queue_target"),
                }
            )
        except UserError as error:
            raise ToolError(str(error)) from None
        return self._propose(
            "duty",
            config,
            f"Включить «Автоведение»: парсер на «{parser['name']}», пока новых в списке меньше "
            f"{config['queue_target']}; пишут "
            + ", ".join(sender["name"] for sender in senders)
            + f" — до {config['daily_limit_per_sender']} в сутки с аккаунта, пауза "
            f"{config['send_interval_seconds']} с",
        )

    # ---------- running a proposal ----------

    def _execute_operator(self, kind: str, params: dict) -> str | None:
        """What the action did, or None when the kind is not the operator's."""
        if kind in {"browser_create", "browser_proxy"}:
            return self._execute_browser(kind, params)
        if kind == "outreach":
            if params["action"] == "start":
                campaign = self.core("outreach.workspace_start", {}).get("campaign") or {}
                return f"«Рассылка» запущена (кампания №{campaign.get('id')})."
            self.core("outreach.workspace_stop", {})
            return "«Рассылка» остановлена."
        if kind == "outreach_senders":
            self.core("outreach.workspace_update", {"sender_ids": params["sender_ids"]})
            return "Отправители «Рассылки» изменены."
        if kind == "campaign_control":
            self.core("outreach.campaign_control", params)
            return f"Кампания №{params['id']}: {VERBS[params['action']]} — сделано."
        if kind == "sender_status":
            self.core("outreach.sender_status", params)
            return f"Аккаунт для рассылки: {SENDER_STATES[params['status']]}."
        if kind == "settings":
            self.core("settings.save", {**self.core("settings.get", {}), **params["changes"]})
            return "Настройки сохранены."
        if kind == "parser_sources":
            if params["action"] == "add":
                self.core("scout.source_add", {"values": params["urls"]})
                return f"Источники добавлены: {len(params['urls'])}."
            enabled = params["action"] == "enable"
            for url in params["urls"]:
                self.core("scout.source_update", {"url": url, "enabled": enabled})
            return f"Источники {'включены' if enabled else 'выключены'}: {len(params['urls'])}."
        if kind == "parser_schedule":
            with self.sessions.begin() as session:
                key = SCHEDULE_PREFIX + params["profile_id"]
                if session.get(Setting, key):
                    raise ToolError("Запуск на аккаунте уже запланирован. Сначала отмени его.")
                session.add(Setting(key=key, value=params))
            return f"Запуск запланирован на {params['starts_at']}. Приложение должно работать."
        if kind == "parser_start":
            self.request_scout(params["profile_id"], params["target"])
            return "Запуск парсера передан приложению: окно откроется, парсер начнёт за минуту."
        if kind == "parser_control":
            cancelled = False
            if params["action"] == "cancel":
                if self._remove_parser_schedule(params["profile_id"]):
                    return "Отложенный запуск парсера отменён."
                kept = [r for r in self.shell_requests if r["profile_id"] != params["profile_id"]]
                cancelled = len(kept) != len(self.shell_requests)
                self.shell_requests.clear()
                self.shell_requests.extend(kept)
            accounts = {item["profile"]["id"]: item for item in self.core("scout.accounts", {})}
            run = (accounts.get(params["profile_id"]) or {}).get("run") or {}
            if run.get("status") not in RUN_OPEN:
                if cancelled:
                    return "Ожидающий запуск парсера отменён."
                raise UserError("На этом аккаунте нет незавершённого запуска парсера.")
            if params["action"] == "resume" and run.get("stage") == "interrupted":
                raise UserError("Запуск прерван перезапуском приложения: запустите парсер заново.")
            self.core("jobs.control", {"id": run["id"], "action": params["action"]})
            return f"Парсер: {VERBS[params['action']]} — сделано."
        if kind == "account_delete":
            profile = params["profile_id"]
            if self.core("browser.runtime.is_open", {"id": profile})["open"]:
                self.core("browser.runtime.close", {"id": profile})
            self.core("browser.delete", {"id": profile})
            return "Аккаунт удалён."
        if kind == "duty":
            self.duty.save(params)
            return "«Автоведение» включено." if params["enabled"] else "«Автоведение» выключено."
        return None
