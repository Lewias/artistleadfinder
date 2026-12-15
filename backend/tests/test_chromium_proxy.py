import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from artist_lead_finder.chromium_runtime import BrowserLaunchError, ChromiumRuntime


@pytest.mark.parametrize("channel", [None, "chrome"])
def test_profile_browser_launch_with_proxy_and_saved_session(monkeypatch, channel):
    cookie = dict(domain=".instagram.com", path="/", name="sessionid", value="fixture")
    record = {"cookies": [cookie], "proxy": {"scheme": "http", "host": "localhost", "port": 8080}}
    if channel:
        record["browser_channel"] = channel
    runtime = ChromiumRuntime(Mock(read=Mock(return_value=record)))
    engine, ready = Mock(), Mock()
    monkeypatch.setattr(runtime, "_engine", lambda: engine)
    monkeypatch.setattr(runtime, "_ready", ready)
    try:
        assert runtime.open("a" * 32)["ok"]
        engine.launch.assert_called_once_with(
            headless=False, proxy={"server": "http://localhost:8080"}, channel=channel
        )
        assert ready.call_count == (0 if channel else 1)
        context = engine.launch.return_value.new_context.return_value
        assert context.add_cookies.call_args.args[0][0]["value"] == "fixture"
    finally:
        runtime.shutdown()


def test_missing_chrome_does_not_fall_back_or_expose_errors(monkeypatch):
    runtime = ChromiumRuntime(
        Mock(read=Mock(return_value={"cookies": [], "browser_channel": "chrome"}))
    )
    engine = Mock()
    engine.launch.side_effect = RuntimeError("sensitive path")
    monkeypatch.setattr(runtime, "_engine", lambda: engine)
    with pytest.raises(BrowserLaunchError, match="Google Chrome") as error:
        runtime.open("a" * 32)
    assert "sensitive" not in str(error.value)
    engine.launch.assert_called_once_with(headless=False, proxy=None, channel="chrome")


def test_proxy_launch_error_never_exposes_playwright_credentials(monkeypatch):
    runtime = ChromiumRuntime(
        SimpleNamespace(
            read=lambda _identifier: {
                "cookies": [],
                "proxy": {
                    "scheme": "socks5",
                    "host": "proxy.example.com",
                    "port": 1080,
                    "username": "user",
                    "password": "secret-do-not-show",
                },
            }
        )
    )

    def fail(**_options):
        raise RuntimeError("Proxy failure: secret-do-not-show")

    runtime.installed = True
    monkeypatch.setattr(runtime, "_engine", lambda: SimpleNamespace(launch=fail))
    with pytest.raises(BrowserLaunchError) as error:
        runtime.open("a" * 32, proxy_override="http://127.0.0.1:20000")
    assert "secret-do-not-show" not in str(error.value)
    assert "прокси" in str(error.value)


def test_first_run_download_blocks_launch_until_ready():
    started = threading.Event()
    release = threading.Event()

    def slow_install():
        started.set()
        return release.wait(5)

    runtime = ChromiumRuntime(SimpleNamespace(), installer=slow_install)
    runtime.installed = False
    runtime.prepare()
    assert started.wait(5)
    with pytest.raises(BrowserLaunchError, match="скачивается"):
        runtime._ready(wait=0.01)
    release.set()
    runtime._ready(wait=5)
    assert runtime.installed


def test_failed_download_reports_and_retries():
    attempts = []
    runtime = ChromiumRuntime(SimpleNamespace(), installer=lambda: attempts.append(1) and False)
    runtime.installed = False
    with pytest.raises(BrowserLaunchError, match="Не удалось скачать"):
        runtime._ready(wait=5)
    runtime.installer = lambda: True
    runtime._ready(wait=5)
    assert runtime.installed and attempts == [1]
