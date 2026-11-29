"""A browser tab controlled through references to visible page elements."""

import re
from urllib.parse import quote, urlsplit
from uuid import uuid4

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import TimeoutError as BrowserTimeout

from .assistant.public_web import public_url
from .errors import UserError
from .instagram_state import account_problem

INSTAGRAM = {"instagram.com", "www.instagram.com"}
THREADS = {"threads.com", "www.threads.com", "threads.net", "www.threads.net"}

ELEMENTS = (
    'a[href],button,summary,[role="link"],[role="button"],'
    '[role="tab"],[role="menuitem"],[role="option"]'
)
AREAS = "div,main,section,aside,ul,nav,article"
DESCRIBE = r"""(element) => {
  const label = element.getAttribute('aria-label') || element.getAttribute('title') ||
    element.innerText || [...element.querySelectorAll('[aria-label],img[alt]')]
      .map(node => node.getAttribute('aria-label') || node.getAttribute('alt')).join(' ');
  const tag = element.tagName.toLowerCase();
  return {
    name: label.trim().replace(/\s+/g, ' ').slice(0, 180),
    role: element.getAttribute('role') || (tag === 'a' ? 'link' : tag),
    url: tag === 'a' ? element.href.slice(0, 2048) : '',
    in_form: Boolean(element.closest('form,[contenteditable="true"]')),
    expanded: element.getAttribute('aria-expanded'),
    collection: Boolean(element.closest('nav,ul,ol,[role="list"],[role="listbox"],[role="grid"]')
      || element.querySelector('time,img')),
    disabled: element.matches(':disabled,[aria-disabled="true"],[download]') ||
      Boolean(element.closest('[inert],[aria-hidden="true"]')),
  };
}"""
VISIBLE = """(rect) => rect.width > 0 && rect.height > 0 &&
  rect.right > 0 && rect.bottom > 0 && rect.left < innerWidth && rect.top < innerHeight"""
SNAPSHOT = f"""([elements, areas]) => {{
  const describe = {DESCRIBE};
  const visible = {VISIBLE};
  const viewport = [innerWidth, innerHeight];
  const onScreen = (element, rect = element.getBoundingClientRect()) => {{
    if (!visible(rect)) return false;
    const style = getComputedStyle(element);
    if (style.visibility !== 'visible' || style.opacity === '0') return false;
    let {{left, top, right, bottom}} = rect;
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {{
      const {{overflowX, overflowY}} = getComputedStyle(parent);
      if (overflowX === 'visible' && overflowY === 'visible') continue;
      const box = parent.getBoundingClientRect();
      if (overflowX !== 'visible') {{
        left = Math.max(left, box.left + parent.clientLeft);
        right = Math.min(right, box.left + parent.clientLeft + parent.clientWidth);
      }}
      if (overflowY !== 'visible') {{
        top = Math.max(top, box.top + parent.clientTop);
        bottom = Math.min(bottom, box.top + parent.clientTop + parent.clientHeight);
      }}
      if (right <= left || bottom <= top) return false;
    }}
    return true;
  }};
  const controls = [];
  const matches = document.querySelectorAll(elements);
  for (let index = 0; index < matches.length && controls.length < 120; index++) {{
    const element = matches[index];
    if (!onScreen(element)) continue;
    const item = describe(element);
    if (!item.disabled && !item.in_form && (item.name || item.url)) {{
      controls.push({{index, ...item}});
    }}
  }}
  const panels = [];
  const containers = document.querySelectorAll(areas);
  for (let index = 0; index < containers.length && panels.length < 12; index++) {{
    const element = containers[index];
    if (element === document.scrollingElement || element.clientHeight < 36 ||
        element.scrollHeight - element.clientHeight < 8 ||
        !/^(auto|scroll|overlay)$/.test(getComputedStyle(element).overflowY) ||
        !onScreen(element)) continue;
    const box = element.getBoundingClientRect();
    const remaining = element.scrollHeight - element.clientHeight - element.scrollTop;
    panels.push({{
      index, name: describe(element).name.slice(0, 110),
      position: Math.round(element.scrollTop),
      remaining: Math.max(0, Math.round(remaining)),
      region: [box.left, box.top, box.width, box.height].map(Math.round),
    }});
  }}
  const messages = [];
  const hidden = 'script,style,noscript,template,[inert],[aria-hidden="true"],' +
    '[contenteditable="true"]';
  if (document.body) {{
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    let length = 0;
    let current;
    while ((current = walker.nextNode()) && length < 10000) {{
      const text = current.textContent.trim();
      const parent = current.parentElement;
      if (!text || !parent || parent.closest(hidden)) continue;
      range.selectNodeContents(current);
      if (!onScreen(parent, range.getBoundingClientRect())) continue;
      messages.push(text.slice(0, 10000 - length));
      length += text.length + 1;
    }}
  }}
  const root = document.scrollingElement;
  return {{
    title: document.title.slice(0, 250), text: messages.join('\u005cn'),
    controls, panels, viewport,
    position: Math.round(window.scrollY),
    remaining: root ? Math.max(0, Math.round(root.scrollHeight - innerHeight - scrollY)) : 0,
  }};
}}"""
READ_CONTROL = re.compile(
    r"^(?:back|next|previous|more|show more|see all|view all|read more|load more|expand|"
    r"details|close|messages|inbox|message requests|requests|primary|general|unread|all|"
    r"menu|следующая|следующий|далее|назад|предыдущая|ещ[её]|показать (?:ещ[её]|все)|"
    r"загрузить ещё|читать далее|подробнее|развернуть|закрыть|сообщения|входящие|"
    r"запросы(?: на переписку)?|основные|общие|непрочитанные|все|меню)$",
    re.I,
)
CHANGE_PATH = re.compile(r"(?:^|/)(?:logout|delete|edit|compose|publish|checkout)(?:/|$)", re.I)
INBOX_HEADING = re.compile(
    r"^(your messages|message requests|primary|ваши сообщения|запросы на переписку|основные)$",
    re.I,
)
NOTIFICATION_PROMPT = re.compile(
    r"^(turn on notifications|enable notifications|включи(?:ть|те) уведомления)\??$", re.I
)
NOT_NOW = re.compile(r"^(not now|не сейчас)$", re.I)
WRITE_CONTROL = re.compile(
    r"^(?:send|post|publish|like|unlike|follow|unfollow|save|delete|remove|block|report|"
    r"share|edit|new message|create|submit|confirm|pay|отправить|опубликовать|"
    r"новое сообщение|создать|удалить|подписаться|поделиться|сохранить|подтвердить|оплатить)\b",
    re.I,
)


def browser_destination(url, signed_in=False):
    target = public_url(url)
    parts = urlsplit(target)
    host = parts.hostname
    if signed_in and host not in INSTAGRAM | THREADS:
        raise UserError("В профиле доступны страницы Instagram и Threads.")
    if CHANGE_PATH.search(parts.path):
        raise UserError("Этот переход меняет данные аккаунта.")
    if "#" in url:
        return target + "#" + quote(urlsplit(url).fragment, safe="%:@/?!$&'()*+,;=-._~")
    return target


class AgentTab:
    def __init__(self, task_id, profile, page, url, guest_browser=None):
        self.task_id = task_id
        self.profile = profile
        self.page = page
        self.guest_browser = guest_browser
        host = urlsplit(url).hostname
        if profile is None:
            self.hosts = {host}
        else:
            self.hosts = INSTAGRAM if host in INSTAGRAM else THREADS
        self.refs = {}
        self.reply_thread: tuple[str, str] | None = None
        self.observed_url = ""
        self.limited = False
        page.route("**/*", self._route)
        page.on("response", self._response)
        page.on("download", lambda download: download.cancel())

    def _route(self, route):
        request = route.request
        top = request.is_navigation_request()
        parts = urlsplit(request.url)
        same = (
            parts.scheme == "https"
            and parts.netloc == parts.hostname
            and parts.hostname in self.hosts
        )
        if (top and not same) or (
            self.profile is None and (not same or request.method not in ("GET", "HEAD"))
        ):
            route.abort()
        else:
            route.fallback()

    def _response(self, response):
        if response.status == 429 and urlsplit(response.url).hostname in self.hosts:
            self.limited = True

    def _target_url(self, url):
        target = browser_destination(url, signed_in=self.profile is not None)
        if urlsplit(target).hostname not in self.hosts:
            raise UserError("Эта ссылка ведёт на другой сайт. Откройте его отдельно.")
        return target

    def _check(self):
        if self.limited:
            raise UserError("Сайт ограничил запросы. Работа с этой вкладкой остановлена.")
        if urlsplit(self.page.url).hostname in INSTAGRAM:
            issue = account_problem(self.page)
            if issue:
                raise UserError(f"Instagram требует внимания в окне аккаунта ({issue}).")

    def navigate(self, url):
        if self.limited:
            self._check()
        target = self._target_url(url)
        self.refs.clear()
        try:
            response = self.page.goto(target, wait_until="domcontentloaded", timeout=9000)
        except BrowserTimeout:
            if self.page.url == "about:blank":
                raise
        else:
            if response and response.status >= 400:
                self._check()
                raise UserError(f"Страница вернула HTTP {response.status}.")
        if self._is_instagram_inbox(target):
            self._check()
            # Keep processing routed requests while the inbox loads after DOMContentLoaded.
            inbox = self.page.get_by_text(INBOX_HEADING).or_(
                self.page.locator('a[href*="/direct/t/"]')
            )
            try:
                inbox.first.wait_for(state="visible", timeout=6500)
            except BrowserTimeout:
                pass
        return self.observe()

    def _is_instagram_inbox(self, url):
        parts = urlsplit(url)
        return (
            self.profile is not None
            and parts.hostname in INSTAGRAM
            and parts.path.rstrip("/") == "/direct/inbox"
        )

    def _dismiss_notification_prompt(self):
        heading = self.page.get_by_text(NOTIFICATION_PROMPT)
        dialog = self.page.get_by_role("dialog").filter(has=heading)
        dismiss = dialog.get_by_role("button", name=NOT_NOW)
        if dismiss.count() == 1 and dismiss.is_visible():
            try:
                dismiss.click(timeout=1500)
            except BrowserTimeout:
                pass

    def _can_click(self, item):
        if item["disabled"] or item["in_form"] or WRITE_CONTROL.match(item["name"]):
            return False
        if item["url"]:
            try:
                self._target_url(item["url"])
            except UserError:
                return False
            return True
        return bool(
            item["role"] in ("tab", "link", "option", "summary")
            or item["expanded"] is not None
            or item["collection"]
            or READ_CONTROL.fullmatch(item["name"])
        )

    def observe(self):
        self._check()
        self._target_url(self.page.url)
        if self._is_instagram_inbox(self.page.url):
            self._dismiss_notification_prompt()
        result = self.page.evaluate(SNAPSHOT, [ELEMENTS, AREAS])
        self.refs.clear()
        self.observed_url = self.page.url
        token = uuid4().hex[:10]
        controls = []
        for item in result.pop("controls"):
            if not self._can_click(item) or len(controls) >= 65:
                continue
            ref = f"{token}-e{item['index']}"
            self.refs[ref] = item
            controls.append(
                {"ref": ref, "role": item["role"], "name": item["name"], "url": item["url"]}
            )
        for panel in result["panels"]:
            index = panel.pop("index")
            panel["ref"] = f"{token}-s{index}"
            self.refs[panel["ref"]] = index
        return {"url": self.observed_url, **result, "elements": controls}

    def click(self, ref):
        self._check()
        item = self.refs.get(ref)
        if not isinstance(item, dict) or self.page.url != self.observed_url:
            raise UserError("Ссылка на элемент устарела. Сначала прочитайте страницу заново.")
        locator = self.page.locator(ELEMENTS).nth(item["index"])
        current = locator.evaluate(DESCRIBE, timeout=1500)
        if current != {key: value for key, value in item.items() if key != "index"}:
            raise UserError("Элемент изменился. Сначала прочитайте страницу заново.")
        if item["url"]:
            return self.navigate(item["url"])
        locator.click(timeout=2000)
        self.page.wait_for_timeout(120)
        return self.observe()

    def scroll(self, direction, area=""):
        self._check()
        if direction not in ("up", "down"):
            raise UserError("Направление прокрутки — up или down.")
        step = -1 if direction == "up" else 1
        if area:
            index = self.refs.get(area)
            if type(index) is not int or self.page.url != self.observed_url:
                raise UserError("Область прокрутки устарела. Сначала прочитайте страницу заново.")
            self.page.locator(AREAS).nth(index).evaluate(
                "(element, step) => { element.scrollTop += step * element.clientHeight * .8; }",
                step,
                timeout=1500,
            )
        else:
            self.page.evaluate("(step) => window.scrollBy(0, step * innerHeight * .8)", step)
        self.page.wait_for_timeout(120)
        return self.observe()

    def back(self):
        self._check()
        self.page.go_back(wait_until="domcontentloaded", timeout=9000)
        return self.observe()

    def close(self):
        try:
            if self.guest_browser is not None:
                self.guest_browser.close()
            elif not self.page.is_closed():
                self.page.close()
        except BrowserError:
            pass
