import os
import secrets

import pytest

from artist_lead_finder import chromium_runtime, secret_box
from artist_lead_finder.account import project
from artist_lead_finder.imessage import service as imessage_service


@pytest.fixture(autouse=True)
def isolated_keychain(monkeypatch):
    """On macOS tests never read or write the developer's login Keychain."""
    key = secrets.token_bytes(32)
    monkeypatch.setattr(secret_box, "_keychain_key", lambda create: key)


@pytest.fixture(autouse=True)
def no_chromium_download(monkeypatch):
    """Tests never download Chromium (the macOS first-run path); they opt in with a fake."""
    monkeypatch.setattr(chromium_runtime, "DOWNLOADS_CHROMIUM", False)


@pytest.fixture(autouse=True)
def no_hostname_lookup(monkeypatch):
    """Tests never resolve this computer's own name: on GitHub's macOS runners that lookup
    can hang (mDNS). The address test patches the socket calls and restores the real one."""
    monkeypatch.setattr(imessage_service, "lan_addresses", lambda: ["192.168.0.10"])


@pytest.fixture(autouse=True)
def no_account_server(monkeypatch):
    """Tests never reach the real account server; account tests bring a fake one."""
    monkeypatch.setattr(project, "SUPABASE_URL", "")
    monkeypatch.setattr(project, "SUPABASE_ANON_KEY", "")


@pytest.fixture(scope="module")
def browser():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", "0")
    sync_api = pytest.importorskip("playwright.sync_api")
    manager = None
    try:
        manager = sync_api.sync_playwright().start()
        instance = manager.chromium.launch(headless=True, channel="chromium")
    except Exception as error:  # pragma: no cover - depends on the local Chromium install
        if manager is not None:
            manager.stop()
        pytest.skip(f"Bundled Chromium unavailable: {error}")
    yield instance
    instance.close()
    manager.stop()
