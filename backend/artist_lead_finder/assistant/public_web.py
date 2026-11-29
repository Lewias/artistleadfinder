"""Read public HTTPS pages and use documented search APIs; no session cookies."""

import http.client
import ipaddress
import json
import os
import re
import socket
import time
from html.parser import HTMLParser
from urllib.parse import quote, urlencode, urljoin, urlsplit, urlunsplit

from ..errors import UserError

BODY_LIMIT = 400_000
USER_AGENT = "ArtistLeadFinder Assistant (https://github.com/Lewias/artistleadfinder)"
BRAVE = "https://api.search.brave.com/res/v1/web/search"


def public_url(value: str) -> str:
    try:
        if (
            not isinstance(value, str)
            or not value
            or len(value) > 2048
            or re.search(r"[\s\\]", value)
        ):
            raise ValueError
        parts = urlsplit(value)
        host = (parts.hostname or "").encode("idna").decode("ascii").rstrip(".")
        if (
            parts.scheme != "https"
            or parts.username is not None
            or parts.port not in (None, 443)
            or not re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", host)
            or host.endswith((".localhost", ".local", ".internal", ".lan", ".home"))
        ):
            raise ValueError
        return urlunsplit(
            (
                "https",
                host,
                quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~"),
                quote(parts.query, safe="%=&/?+:@!$'()*,-._~;"),
                "",
            )
        )
    except (ValueError, UnicodeError):
        raise UserError("Доступны только публичные HTTPS-страницы.") from None


def addresses(host: str) -> list[str]:
    found = list(
        dict.fromkeys(row[4][0] for row in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
    )
    for address in found:
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise UserError("Локальные и служебные адреса недоступны.")
    return found[:3]


class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self, host, address, timeout):
        super().__init__(host, timeout=timeout)
        self.address = address

    def connect(self):
        sock = socket.create_connection((self.address, 443), timeout=self.timeout)
        try:
            self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
        except OSError:
            sock.close()
            raise


def _request(url, headers, deadline):
    host = urlsplit(url).netloc
    parsed = urlsplit(url)
    target = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    for address in addresses(host):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        conn = PinnedHTTPS(host, address, min(remaining, 6))
        try:
            conn.request("GET", target, headers={"User-Agent": USER_AGENT, **headers})
            with conn.getresponse() as response:
                status = response.status
                if status in (301, 302, 303, 307, 308):
                    return status, response.getheader("Location"), "", b""
                if status != 200:
                    return status, None, "", b""
                data = bytearray()
                while len(data) < BODY_LIMIT:
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    chunk = response.read1(min(16_384, BODY_LIMIT - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                return status, None, response.headers.get_content_type(), bytes(data)
        except (OSError, http.client.HTTPException):
            continue
        finally:
            conn.close()
    raise UserError("Страница недоступна или не ответила вовремя.")


def fetch(value, *, headers=None):
    url = public_url(value)
    deadline = time.monotonic() + 15
    try:
        for _ in range(4):
            status, location, content_type, body = _request(url, headers or {}, deadline)
            if status == 200:
                return url, content_type, body.decode("utf-8", errors="replace")
            if location and not headers:
                url = public_url(urljoin(url, location))
                continue
            raise UserError(f"Сайт вернул HTTP {status}. Откройте другой источник.")
    except OSError:
        raise UserError("Не удалось подключиться к сайту.") from None
    raise UserError("Слишком много перенаправлений.")


class PageText(HTMLParser):
    OMIT = {"script", "style", "template", "svg", "noscript", "head", "nav", "footer", "form"}
    BLOCKS = {"p", "div", "article", "section", "br", "li", "h1", "h2", "h3", "tr", "main"}

    def __init__(self):
        super().__init__()
        self.omit = []
        self.title = []
        self.in_title = False
        self.chunks = []
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in self.OMIT:
            self.omit.append(tag)
        if self.omit:
            return
        if tag in self.BLOCKS:
            self.chunks.append("\n")
        if tag == "a" and len(self.links) < 100:
            href = dict(attrs).get("href")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if self.omit and tag == self.omit[-1]:
            self.omit.pop()
        elif not self.omit and tag in self.BLOCKS:
            self.chunks.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.omit:
            self.chunks.append(data)

    def text(self):
        return "\n".join(
            line for raw in "".join(self.chunks).splitlines() if (line := " ".join(raw.split()))
        )


def read_page(url):
    url, mime, body = fetch(url)
    if mime not in ("text/html", "application/xhtml+xml", "text/plain", "text/markdown"):
        raise UserError("Страница не содержит поддерживаемый текстовый формат.")
    if mime in ("text/plain", "text/markdown"):
        return {"url": url, "text": body[:10_000], "truncated": len(body) > 10_000}
    page = PageText()
    page.feed(body)
    text = page.text()
    if not text:
        raise UserError("Сайт не вернул читаемый текст. Попробуйте другой источник.")
    links = {}
    for href in page.links:
        try:
            link = public_url(urljoin(url, href))
        except UserError:
            continue
        if link != url:
            links.setdefault(link, None)
    return {
        "url": url,
        "title": " ".join(page.title).strip()[:250],
        "text": text[:10_000],
        "truncated": len(text) > 10_000,
        "links": list(links)[:15],
    }


def _plain(value):
    page = PageText()
    page.feed(str(value or ""))
    return page.text()[:450]


def search(query, language="ru"):
    if not isinstance(query, str) or not query.strip() or len(query) > 400:
        raise UserError("Введите поисковый запрос до 400 символов.")
    language = "en" if language == "en" else "ru"
    key = os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
    if key:
        params = urlencode({"q": query, "count": 6, "search_lang": language})
        _, _, body = fetch(f"{BRAVE}?{params}", headers={"X-Subscription-Token": key})
        rows = json.loads(body).get("web", {}).get("results", [])
        provider = "Brave Search"
        items = [
            {
                "title": row.get("title"),
                "url": row.get("url"),
                "snippet": _plain(row.get("description")),
            }
            for row in rows[:6]
        ]
    else:
        base = f"https://{language}.wikipedia.org"
        params = urlencode({"q": query, "limit": 6})
        _, _, body = fetch(f"{base}/w/rest.php/v1/search/page?{params}")
        rows = json.loads(body).get("pages", [])
        provider = "Wikipedia"
        items = [
            {
                "title": row.get("title"),
                "url": f"{base}/wiki/{quote(str(row.get('key') or ''))}",
                "snippet": _plain(row.get("excerpt")),
            }
            for row in rows[:6]
        ]
    return {"provider": provider, "results": items}
