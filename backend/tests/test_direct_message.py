"""Sending through Instagram's interface, against local stand-in pages in real Chromium.

Every request is answered by `page.route`: nothing reaches Instagram.
"""

import json
import os

import pytest

from artist_lead_finder import direct_message
from artist_lead_finder.direct_message import send_direct
from artist_lead_finder.inbox.reader import read_thread

os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")
sync_api = pytest.importorskip("playwright.sync_api")

PROFILE = """<!doctype html><meta charset="utf-8"><body><main>
<h2>{name}</h2>{buttons}</main>
<div role="button">Сообщения</div>
<script>
const button = [...document.querySelectorAll('main [role=button]')]
  .find(item => item.textContent === 'Отправить сообщение');
if (button) button.onclick = () => setTimeout(() => {{
  history.pushState(null, '', '/direct/t/340282366/');
  document.querySelector('main').innerHTML =
    {reply_header} + '<div id="log"></div><div style="height:100px"></div>' + {history} +
    '<div id="thread" style="display:flex;flex-direction:column"></div>' +
    '<div role="textbox" contenteditable="true" aria-label="Сообщение"></div>';
  const box = document.querySelector('[role=textbox]');
  box.addEventListener('keydown', event => {{
    if (event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    window.sent = (window.sent || []).concat(box.innerText);
    // Instagram shows the sent message as a new bubble on our side.
    const bubble = document.createElement('div');
    bubble.style.alignSelf = 'flex-end';
    bubble.innerHTML = '<div dir="auto"></div>';
    bubble.firstChild.innerText = box.innerText;
    document.querySelector('#thread').appendChild(bubble);
    box.innerHTML = '';
    if ({fail_send}) document.querySelector('#log').textContent = 'Не удалось отправить';
  }});
}}, 300);
</script></body>"""
FOLLOW = '<button type="button">Подписаться</button>'
MESSAGE = '<div role="button" tabindex="0">Отправить сообщение</div>'


@pytest.fixture(scope="module")
def browser():
    try:
        with sync_api.sync_playwright() as playwright:
            chromium = playwright.chromium.launch(headless=True, channel="chromium")
            yield chromium
            chromium.close()
    except Exception as error:  # Chromium is not installed in this environment.
        pytest.skip(f"Chromium unavailable: {type(error).__name__}")


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(direct_message, "PROFILE_WAIT", 3.0)
    monkeypatch.setattr(direct_message, "PROFILE_RETRY_WAIT", 1.0)
    monkeypatch.setattr(direct_message, "PICKER_WAIT", 1.5)
    monkeypatch.setattr(direct_message, "DIALOG_WAIT", 3.0)
    monkeypatch.setattr(direct_message, "CONFIRM_WAIT", 2.5)
    monkeypatch.setattr(direct_message, "SETTLE", 0.4)
    monkeypatch.setattr(direct_message, "HISTORY_WAIT", 0.6)


# Earlier messages of a thread: theirs on the left, ours on the right of the column.
HISTORY = (
    '\'<div style="height:300px"></div>'
    '<div style="display:flex;flex-direction:column">'
    '<div style="align-self:flex-start"><div dir="auto">yo who dis</div></div>'
    '<div style="align-self:flex-end"><div dir="auto">sent u beats last week</div></div>'
    "</div>'"
)


def profile_page(browser, username, buttons, fail_send=False, history=False, reply_header=False):
    page = browser.new_page(viewport={"width": 1280, "height": 720})
    html = PROFILE.format(
        name=username,
        buttons=buttons,
        fail_send=str(fail_send).lower(),
        history=HISTORY if history else "''",
        reply_header=json.dumps(f'<a href="/{username}/">@{username}</a>' if reply_header else ""),
    )
    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
    page.goto(f"https://www.instagram.com/{username}/")
    return page


def test_sends_through_the_message_button(browser):
    page = profile_page(browser, "jaycarter", FOLLOW + MESSAGE)
    result = send_direct(page, "jaycarter", "Yo Jay\nlets work")
    assert result == {"outcome": "sent", "thread_id": "340282366", "confirmed": "interface"}
    assert page.evaluate("window.sent") == ["Yo Jay\nlets work"]
    page.close()


@pytest.mark.parametrize("text", ["Привет, подскажите\nесть ли доставка? 🔥", "hey"])
def test_editor_focus_loss_does_not_drop_text_or_type_into_another_field(browser, text):
    page = profile_page(browser, "jaycarter", FOLLOW + MESSAGE)
    page.evaluate("""() => {
      const other = document.createElement('input');
      other.id = 'distraction';
      document.body.appendChild(other);
      document.addEventListener('input', event => {
        if (event.target.matches('[contenteditable]') && event.target.innerText.length === 3) {
          window.focusLosses = (window.focusLosses || 0) + 1;
          other.focus();
        }
      });
    }""")
    result = send_direct(page, "jaycarter", text)
    assert result["outcome"] == "sent"
    assert page.evaluate("window.focusLosses") == 1
    assert page.evaluate("window.sent") == [text]
    assert page.locator('#distraction').input_value() == ""
    page.close()


def test_persistent_editor_mismatch_sends_nothing_and_clears_draft(browser):
    page = profile_page(browser, "jaycarter", FOLLOW + MESSAGE)
    page.evaluate("""() => {
      document.addEventListener('beforeinput', event => {
        if (event.target.matches('[contenteditable]') && event.data === 'x')
          event.preventDefault();
      });
    }""")
    result = send_direct(page, "jaycarter", "text")
    assert result == {
        "outcome": "error", "error": "typing_mismatch", "expected_length": 4, "actual_length": 3
    }
    assert page.evaluate("window.sent") is None
    assert page.locator('[role=textbox]').inner_text().strip() == ""
    page.close()


def test_someone_already_in_direct_is_not_written_to(browser):
    page = profile_page(browser, "jaycarter", MESSAGE, history=True)
    assert send_direct(page, "jaycarter", "Yo Jay")["error"] == "existing_thread"
    assert page.evaluate("window.sent") is None
    assert page.locator("[role=textbox]").inner_text() == ""
    page.close()


def test_manual_reply_checks_the_header_and_uses_the_existing_conversation(browser):
    page = profile_page(
        browser, "jaycarter", FOLLOW + MESSAGE, history=True, reply_header=True
    )
    thread = read_thread(page, "jaycarter", for_reply=True)
    assert thread["outcome"] == "read" and thread["thread_id"] == "340282366"
    assert {"side": "in", "text": "yo who dis"} in thread["messages"]
    assert send_direct(
        page, "someoneelse", "Wrong recipient", mode="reply", claim_reply=lambda: True
    )["error"] == "wrong_recipient"
    sends = []

    def claim():
        if sends:
            return False
        sends.append("claimed")
        return True

    options = {"mode": "reply", "claim_reply": claim}
    assert send_direct(page, "jaycarter", "It's $100", **options) == {
        "outcome": "sent", "thread_id": "340282366", "confirmed": "interface",
    }
    result = send_direct(page, "jaycarter", "It's $100", **options)
    assert result["error"] == "reply_already_attempted"
    assert page.evaluate("window.sent") == ["It's $100"]
    page.close()


# Some accounts get the thread as a small chat window over the profile: the URL stays on
# the profile, and the profile's own texts sit left and right of the window's middle.
POPUP = """<!doctype html><meta charset="utf-8"><body><main>
<h2>{name}</h2>
<div style="display:flex;justify-content:space-between;width:1200px">
  <div dir="auto">Rapper from Chicago</div><div dir="auto">1 200 followers</div>
</div>
<div style="display:flex;justify-content:space-between;width:1200px;height:400px">
  <div dir="auto">new single out now</div><div dir="auto">link in bio</div>
</div>
<div role="button" tabindex="0">Отправить сообщение</div></main>
<script>
document.querySelector('main [role=button]').onclick = () => setTimeout(() => {{
  const chat = document.createElement('div');
  chat.style = 'position:fixed;right:20px;bottom:0;width:340px;height:430px;' +
    'display:flex;flex-direction:column;background:#fff';
  chat.innerHTML = '<div style="height:60px"><div dir="auto">{name}</div></div>' +
    '<div style="flex:1;display:flex;flex-direction:column;justify-content:flex-end">' +
    {history} + '</div>' +
    '<div role="textbox" contenteditable="true" aria-label="Сообщение"></div>';
  document.body.appendChild(chat);
  const box = chat.querySelector('[role=textbox]');
  box.addEventListener('keydown', event => {{
    if (event.key !== 'Enter' || event.shiftKey) return;
    event.preventDefault();
    window.sent = (window.sent || []).concat(box.innerText);
    const bubble = document.createElement('div');
    bubble.style.alignSelf = 'flex-end';
    bubble.innerHTML = '<div dir="auto"></div>';
    bubble.firstChild.innerText = box.innerText;
    chat.children[1].appendChild(bubble);
    box.innerHTML = '';
  }});
}}, 300);
</script></body>"""
POPUP_HISTORY = '\'<div style="align-self:flex-start"><div dir="auto">yo who dis</div></div>\''


def popup_page(browser, username, history=False):
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    html = POPUP.format(name=username, history=POPUP_HISTORY if history else "''")
    page.route("**/*", lambda route: route.fulfill(status=200, content_type="text/html", body=html))
    page.goto(f"https://www.instagram.com/{username}/")
    return page


def test_a_chat_window_over_the_profile_is_read_on_its_own(browser):
    """The profile's texts around the window are not taken for an earlier conversation."""
    page = popup_page(browser, "jaycarter")
    assert send_direct(page, "jaycarter", "Yo Jay") == {
        "outcome": "sent",
        "thread_id": "",
        "confirmed": "interface",
    }
    assert page.evaluate("window.sent") == ["Yo Jay"]
    page.close()
    page = popup_page(browser, "jaycarter", history=True)
    assert send_direct(page, "jaycarter", "Yo Jay")["error"] == "existing_thread"
    assert page.evaluate("window.sent") is None
    page.close()


def test_follow_only_profile_is_not_written_to(browser):
    """Only «Подписаться» and no Direct route either: nothing is sent, and a slow page
    is not taken for closed messages (Direct has to refuse the recipient for that)."""
    page = profile_page(browser, "followonly", FOLLOW)
    assert send_direct(page, "followonly", "hi")["error"] == "dialog"
    assert page.evaluate("window.sent") is None
    page.close()


def test_a_send_error_shown_by_instagram_is_a_refusal(browser):
    page = profile_page(browser, "jaycarter", MESSAGE, fail_send=True)
    assert send_direct(page, "jaycarter", "hi")["error"] == "rejected"
    page.close()
    page = profile_page(browser, "jaycarter", MESSAGE, fail_send=True)
    assert send_direct(page, "jaycarter", "hi", rate_limited=lambda: True)["error"] == (
        "rate_limited"
    )
    page.close()


def test_wrong_page_or_input_sends_nothing(browser):
    page = profile_page(browser, "someoneelse", MESSAGE)
    assert send_direct(page, "jaycarter", "hi")["error"] == "no_instagram_tab"
    assert send_direct(page, "someoneelse", "")["error"] == "bad_request"
    assert page.evaluate("window.sent") is None
    page.close()


def test_logged_out_profile_overlay_requires_login_without_retrying_message(browser):
    page = profile_page(browser, "jaycarter", "<button>Log in</button><button>Sign up</button>")
    assert send_direct(page, "jaycarter", "yo lets work") == {"outcome": "error", "error": "login"}
    assert page.evaluate("window.sent") is None
    page.close()
