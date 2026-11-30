from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from sqlalchemy import select

from artist_lead_finder.database import open_database
from artist_lead_finder.errors import UserError
from artist_lead_finder.lead_scout import memory
from artist_lead_finder.lead_scout.candidates import ScoutCandidate, clean_username
from artist_lead_finder.lead_scout.classification import AIClassificationResult, AITransientError
from artist_lead_finder.lead_scout.contacts import extract_emails, extract_phones
from artist_lead_finder.lead_scout.discovery import post_url
from artist_lead_finder.models import (
    Lead,
    LeadScoutProfile,
    ScoutProcessedPost,
    ScoutProcessedProfile,
    ScoutRun,
    ScoutSource,
    utcnow,
)
from artist_lead_finder.service import ApplicationService

SOURCE = "https://www.instagram.com/rapdaily/"
ACCOUNT = "a" * 32


def test_contacts_are_normalised_and_deduplicated():
    text = "Booking: Mgmt@Example.com, mgmt@example.com. Call +1 (404) 555-0199 · 12.5k followers"
    assert extract_emails(text) == ["mgmt@example.com"]
    assert extract_phones(text, "WhatsApp: +14045550199") == ["+14045550199"]
    assert extract_phones("2500 followers 100 following 2024") == []


def test_candidates_reject_system_links():
    assert clean_username("https://www.instagram.com/New.Rapper/") == "new.rapper"
    assert clean_username("@explore") is None
    assert clean_username("https://www.instagram.com/p/abc/") is None
    assert clean_username("https://evil.test/artist/") is None
    with pytest.raises(ValueError):
        ScoutCandidate("a", "b", "dm")
    assert post_url("https://www.instagram.com/tv/Xy1/") == "https://www.instagram.com/tv/Xy1/"
    assert post_url("https://instagram.com/reels/Ab2/") == "https://www.instagram.com/reel/Ab2/"


def test_source_rotation_and_cooldown(tmp_path):
    engine, sessions = open_database(tmp_path / "rotation.db")
    with sessions.begin() as session:
        for index, name in enumerate("abcdef"):
            session.add(
                ScoutSource(
                    url=f"https://www.instagram.com/{name}/",
                    added_at=utcnow() + timedelta(seconds=index),
                )
            )
    names = []
    for _ in range(4):
        with sessions.begin() as session:
            picked, _ = memory.pick_sources(session, 2, 24, skip_recent=True)
        names.append("".join(url.split("/")[-2] for url in picked))
    assert names == ["ab", "cd", "ef", "ab"]
    with sessions.begin() as session:
        session.get(ScoutSource, "https://www.instagram.com/c/").last_scanned_at = utcnow()
        memory.state_set(session, "source_cursor", 2)
    with sessions.begin() as session:
        picked, cooling = memory.pick_sources(session, 2, 24, skip_recent=True)
    assert [url.split("/")[-2] for url in picked] == ["d", "e"]
    assert cooling == ["https://www.instagram.com/c/"]
    # Rotation off: every run starts from the top and the cursor stays where it was.
    with sessions.begin() as session:
        picked, _ = memory.pick_sources(session, 2, 24, skip_recent=False, rotate=False)
        assert [url.split("/")[-2] for url in picked] == ["a", "b"]
        assert memory.state_get(session, "source_cursor") == 5
    engine.dispose()


def test_start_releases_sources_left_scanning_without_a_run(scout):
    service, sessions = scout
    pending = "https://www.instagram.com/pending/"
    owned = "https://www.instagram.com/owned/"
    recent = "https://www.instagram.com/recent/"
    limited = "https://www.instagram.com/limited/"
    service.call(
        "settings.save",
        {
            "scout_methods": ["posts"],
            "scout_sources_per_run": 5,
            "scout_skip_recent_sources": True,
            "scout_source_cooldown_hours": 24,
        },
    )
    service.call("scout.source_add", {"values": [owned]})
    active = service.call("scout.start_internal", {"profile_id": "b" * 32})["id"]
    service.call("jobs.control", {"id": active, "action": "pause"})
    service.call("scout.source_add", {"values": [SOURCE, pending, recent, limited]})
    with sessions.begin() as session:
        orphan = session.get(ScoutSource, SOURCE)
        orphan.status, orphan.leads_found = "scanning", 14
        session.get(ScoutSource, pending).status = "queued"
        session.get(ScoutSource, owned).status = "scanning"
        scanned = session.get(ScoutSource, recent)
        scanned.status, scanned.last_scanned_at = "done", utcnow() - timedelta(hours=13)
        session.get(ScoutSource, limited).status = "rate_limited"

    rows = {row["url"]: row for row in service.call("scout.source_list", {})}
    assert (rows[SOURCE]["status"], rows[SOURCE]["availability"]) == ("stopped", "ready")
    assert rows[owned]["availability"] == "busy"
    assert rows[recent]["availability"] == "cooldown" and rows[recent]["available_at"]
    assert rows[limited]["availability"] == "rate_limited"
    job = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    with sessions() as session:
        assert session.get(ScoutRun, job).stats["sources"] == [SOURCE, pending]
        orphan = session.get(ScoutSource, SOURCE)
        assert (orphan.status, orphan.leads_found, orphan.last_scanned_at) == ("queued", 14, None)
        assert session.get(ScoutSource, owned).status == "scanning"
        assert session.get(ScoutSource, recent).status == "done"
        assert session.get(ScoutSource, limited).status == "rate_limited"


def test_concurrent_starts_can_only_reserve_the_source_once(scout):
    service, sessions = scout
    service.call("scout.source_add", {"values": [SOURCE]})
    together = Barrier(2, timeout=15)

    def start(profile):
        together.wait()
        try:
            return service.call("scout.start_internal", {"profile_id": profile})["id"]
        except UserError as error:
            assert "Занято запусками — 1" in str(error)
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(start, [ACCOUNT, "b" * 32]))
    assert sum(job is not None for job in results) == 1
    with sessions() as session:
        runs = list(session.scalars(select(ScoutRun)))
        assert len(runs) == 1 and runs[0].stats["sources"] == [SOURCE]


def test_failed_queue_setup_does_not_consume_the_rotation_cursor(scout, monkeypatch):
    service, sessions = scout
    service.call("scout.source_add", {"values": [SOURCE, "https://www.instagram.com/beatsdaily/"]})
    service.call("settings.save", {"scout_sources_per_run": 1})

    def fail_setup(*args):
        raise RuntimeError("fixture setup failed")

    with monkeypatch.context() as fixture:
        fixture.setattr(service.scout, "_prepare_profile", fail_setup)
        with pytest.raises(RuntimeError, match="fixture setup failed"):
            service.call("scout.start_internal", {"profile_id": ACCOUNT})
    with sessions() as session:
        assert list(session.scalars(select(ScoutRun))) == []
        assert memory.state_get(session, "source_cursor") is None
        assert session.get(ScoutSource, SOURCE).status == "new"
    job = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    assert service.call("capture.state", {"id": job})["url"] == SOURCE


def test_settings_of_an_older_version_still_save(scout):
    from artist_lead_finder.models import Setting

    service, sessions = scout
    with sessions.begin() as session:
        session.add(Setting(key="scout_follow_max", value=250))
        session.add(Setting(key="scout_following_max", value=40))
        session.add(Setting(key="removed_long_ago", value=1))
    loaded = service.call("settings.get", {})
    assert (loaded["scout_followers_max"], loaded["scout_following_max"]) == (250, 40)
    assert "scout_follow_max" not in loaded and "removed_long_ago" not in loaded
    # The UI sends back everything it got.
    assert service.call("settings.save", loaded)["scout_followers_max"] == 250


def profile_page(name, bio, followers=2500, category="", links=(), user_id=None, captions=()):
    header = (
        f"{name}\n{category}\n{followers} followers 100 following 40 posts\n{bio}"
        if category
        else (f"{name}\n{followers} followers 100 following 40 posts\n{bio}")
    )
    return dict(
        url=f"https://www.instagram.com/{name}/",
        ready=True,
        title=f"{name} (@{name})",
        header=header,
        description=f'{followers} Followers - Artist on Instagram: "{bio}"',
        links=list(links),
        external_url=links[0] if links else "",
        captions=list(captions),
        # Distinct Instagram ids: a shared id means one account and merges leads.
        user_id=user_id or str(1000 + sum(map(ord, name))),
    )


@pytest.fixture
def scout(tmp_path):
    engine, sessions = open_database(tmp_path / "scout.db")
    service = ApplicationService(sessions, tmp_path)
    service.scout.ai = None
    yield service, sessions
    service.shutdown()
    engine.dispose()


def run_pages(service, settings, pages, sources=(SOURCE,)):
    # Profile pages are committed as page snapshots unless a test turns the API step on.
    service.call("settings.save", {"profiles_per_hour": 0, **settings})
    service.call("scout.source_add", {"values": list(sources)})
    job = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    visited = []
    while (state := service.call("capture.state", {"id": job}))["status"] == "running":
        visited.append((state["kind"], state["url"]))
        service.call("scout.commit_internal", {"id": job, "snapshot": pages(state)})
    return job, state, visited


def test_producers_and_music_pages_found_join_the_sources(scout):
    service, sessions = scout
    post = "https://www.instagram.com/p/C1/"
    profiles = {
        "beat_maker": profile_page(
            "beat_maker",
            "Music producer, beatmaker. Beats for sale, type beats",
            links=["https://beatstars.com/beat_maker"],
        ),
        # Past the followers range: not a lead, still a source.
        "rap_news": profile_page(
            "rap_news",
            "Hip-hop music blog and news. Submit your music for a feature, promo for artists",
            followers=250_000,
        ),
        "tiny_beats": profile_page(
            "tiny_beats",
            "Music producer, beatmaker. Beats for sale",
            followers=300,
            links=["https://beatstars.com/tiny"],
        ),
        "removed_beats": profile_page(
            "removed_beats",
            "Music producer, beatmaker. Beats for sale",
            links=["https://beatstars.com/removed"],
        ),
        "artist_one": profile_page(
            "artist_one", "Rapper. New single out now", links=["https://open.spotify.com/a"]
        ),
    }
    # A source the user deleted earlier is not added back by the scout.
    removed = "https://www.instagram.com/removed_beats/"
    service.call("scout.source_add", {"values": [removed]})
    service.call("scout.source_remove", {"url": removed})

    def pages(state):
        kind, url = state["kind"], state["url"]
        if kind == "source":
            return dict(url=url, ready=True, posts=[post])
        if kind == "post":
            return dict(url=url, ready=True, author="rapdaily", collaborators=list(profiles))
        return profiles[url.rstrip("/").split("/")[-1]]

    job, state, _ = run_pages(
        service, {"scout_methods": ["posts"], "scout_max_followers": 50_000}, pages
    )
    assert state["status"] == "completed"
    rows = {row["username"]: row for row in service.call("scout.source_list", {})}
    assert set(rows) == {"rapdaily", "beat_maker", "rap_news"}
    assert (rows["beat_maker"]["found_as"], rows["beat_maker"]["found_via"]) == (
        "producer",
        "rapdaily",
    )
    assert rows["rap_news"]["found_as"] == "media" and rows["rap_news"]["enabled"]
    assert rows["rapdaily"]["found_as"] is None
    assert state["stats"]["sources_added"] == 2
    # A rotation run that read its sources takes the new ones in the same run.
    assert "https://www.instagram.com/beat_maker/" in state["stats"]["sources"]
    assert rows["beat_maker"]["last_scanned_at"] is not None
    notices = service.call("capture.state", {"id": job})["notices"]
    assert any("@beat_maker: продюсер, добавлен в источники" in n for n in notices)
    with sessions() as session:
        assert {lead.username for lead in session.scalars(select(Lead))} == {"artist_one"}
    # Added by hand again, the source is no longer remembered as deleted.
    service.call("scout.source_add", {"values": [removed]})
    with sessions() as session:
        assert removed not in memory.state_get(session, "removed_sources", [])


def test_auto_sources_can_be_turned_off(scout):
    service, _ = scout
    producer = profile_page(
        "beat_maker", "Music producer, beatmaker. Beats for sale", links=["https://beatstars.com/b"]
    )

    def pages(state):
        kind, url = state["kind"], state["url"]
        if kind == "source":
            return dict(url=url, ready=True, posts=["https://www.instagram.com/p/C1/"])
        if kind == "post":
            return dict(url=url, ready=True, author="rapdaily", collaborators=["beat_maker"])
        return producer

    run_pages(service, {"scout_methods": ["posts"], "scout_auto_sources": []}, pages)
    assert [row["username"] for row in service.call("scout.source_list", {})] == ["rapdaily"]


def test_full_flow_posts_tagged_followers_to_leads(scout):
    service, sessions = scout
    post = "https://www.instagram.com/p/C1/"
    collab = "https://www.instagram.com/p/C2/"
    tagged = "https://www.instagram.com/p/T1/"
    profiles = {
        "artist_one": profile_page(
            "artist_one", "Rapper. bookings: one@mail.com", links=["https://open.spotify.com/a"]
        ),
        "producer_two": profile_page(
            "producer_two", "Music producer, beatmaker", links=["https://beatstars.com/p"]
        ),
        "too_big": profile_page("too_big", "Singer", followers=2_000_000),
        "photo_guy": profile_page("photo_guy", "Wedding photographer"),
        "fan_one": profile_page(
            "fan_one", "Rapper and songwriter · new album out now", category="Musician/band"
        ),
    }

    def pages(state):
        kind, url = state["kind"], state["url"]
        if kind == "source":
            return dict(url=url, ready=True, posts=[post, collab])
        if kind == "tagged_grid":
            return dict(url=url, ready=True, posts=[tagged])
        if kind == "followers":
            assert state["args"] == {"pageSize": 12, "delayMs": 2000, "max": 100}
            return dict(url=url, ready=True, users=["rapdaily", "fan_one", "photo_guy"])
        if kind == "post" and url == post:
            return dict(
                url=url,
                ready=True,
                author="rapdaily",
                collaborators=["rapdaily", "too_big"],
            )
        if kind == "post":
            return dict(
                url=url,
                ready=True,
                author="rapdaily",
                collaborators=["rapdaily", "artist_one"],
            )
        if kind == "tagged_post":
            return dict(url=url, ready=True, author="producer_two", collaborators=[])
        return profiles[url.rstrip("/").split("/")[-1]]

    job, state, visited = run_pages(
        service,
        {
            "scout_methods": ["posts", "tagged", "followers"],
            "scout_profile_type": "artists_producers",
            "scout_max_followers": 1_000_000,
        },
        pages,
    )
    kinds = [kind for kind, _ in visited]
    assert kinds[:3] == ["source", "tagged_grid", "followers"]
    assert state["status"] == "completed"
    stats = state["stats"]
    assert (stats["leads"], stats["discovered"]) == (3, 5)
    metrics = stats["providers"]["rapdaily"]
    assert metrics["posts"]["itemsProcessed"] == 2 and metrics["posts"]["candidatesFound"] == 2
    assert metrics["tagged"]["candidatesFound"] == 1
    with sessions() as session:
        leads = {row.username: row for row in session.scalars(select(Lead))}
        assert set(leads) == {"artist_one", "producer_two", "fan_one"}
        details = session.get(LeadScoutProfile, leads["artist_one"].id)
        assert details.profile_type == "artist" and details.discovery_method == "post"
        assert details.source_username == "rapdaily" and details.origin_url == collab
        assert details.emails == ["one@mail.com"] and details.instagram_id == str(
            1000 + sum(map(ord, "artist_one"))
        )
        assert details.posts_count == 40
        assert session.get(LeadScoutProfile, leads["producer_two"].id).discovery_method == "tagged"
        assert session.get(LeadScoutProfile, leads["fan_one"].id).discovery_method == "followers"
        skipped = {
            row.username: row.reason
            for row in session.scalars(select(ScoutProcessedProfile))
            if row.result == "skipped"
        }
        assert skipped == {"too_big": "FOLLOWERS_TOO_HIGH", "photo_guy": "WRONG_PROFILE_TYPE"}
        assert session.get(ScoutProcessedPost, "C1").status == "processed"
        # Tagged publications live in their own namespace.
        assert session.get(ScoutProcessedPost, "tagged:rapdaily:T1").kind == "tagged_post"
        source = session.get(ScoutSource, SOURCE)
        assert (source.status, source.leads_found) == ("done", 3) and source.last_scanned_at
    events = service.call("scout.events", {"job_id": job})
    types = [event["type"] for event in events]
    for expected in (
        "scout:run-started",
        "scout:source-started",
        "scout:candidate-found",
        "scout:profile-resolving",
        "scout:profile-resolved",
        "scout:classification-started",
        "scout:classification-completed",
        "scout:profile-skipped",
        "scout:lead-created",
        "scout:source-completed",
        "scout:completed",
    ):
        assert expected in types
    log = next(
        e["payload"]["log"]
        for e in events
        if e["type"] == "scout:lead-created" and e["payload"]["username"] == "artist_one"
    )
    assert "[Scout][@rapdaily][@artist_one]" in log and "RESULT:\nLEAD CREATED" in log
    assert "Filters:\n" in log and "profile type: pass (artist)" in log
    assert "[Classifier][@artist_one]" in log
    assert "+5 Bio contains strong artist term: rapper" in log
    skip_log = next(
        e["payload"]["log"]
        for e in events
        if e["payload"].get("username") == "too_big" and "log" in e["payload"]
    )
    assert "RESULT:\nSKIPPED\n\nReason:\nFOLLOWERS_TOO_HIGH\n2000000 > max 1000000" in skip_log

    # Next run: the source is in cooldown, so nothing to start.
    with pytest.raises(ValueError, match="кулдауна"):
        service.call("scout.start_internal", {"profile_id": ACCOUNT})


def test_ai_uncertain_mode_and_contacts_filter(scout):
    service, sessions = scout
    calls = []

    class FakeAI:
        def classify(self, profile, local=None, *, model, timeout):
            calls.append(profile.username)
            return AIClassificationResult("artist", 81, model)

    service.scout.ai = FakeAI()
    post = "https://www.instagram.com/p/A1/"
    profiles = {
        # One weak signal: uncertain locally, AI decides.
        "maybe_artist": profile_page("maybe_artist", "dj · contact: maybe@mail.com"),
        "clear_artist": profile_page(
            "clear_artist",
            "Rapper, singer. new single out now · clear@mail.com",
            links=["https://open.spotify.com/c"],
        ),
        "no_contact": profile_page("no_contact", "Rapper and singer, new album out now"),
    }

    def pages(state):
        if state["kind"] == "source":
            return dict(url=state["url"], ready=True, posts=[post])
        if state["kind"] == "post":
            return dict(
                url=post,
                ready=True,
                author="rapdaily",
                collaborators=list(profiles),
            )
        return profiles[state["url"].rstrip("/").split("/")[-1]]

    job, state, _ = run_pages(
        service,
        {
            "scout_methods": ["posts"],
            "scout_only_contacts": True,
            "scout_ai_mode": "uncertain",
        },
        pages,
    )
    assert calls == [
        "maybe_artist"
    ]  # AI only for the uncertain profile, never for the filtered one
    with sessions() as session:
        leads = {row.username: row for row in session.scalars(select(Lead))}
        assert set(leads) == {"maybe_artist", "clear_artist"}
        ai_row = session.get(LeadScoutProfile, leads["maybe_artist"].id)
        assert (ai_row.ai_model, ai_row.ai_confidence, ai_row.profile_confidence) == (
            "anthropic/claude-haiku-4.5",
            81,
            81,
        )
        assert session.get(ScoutProcessedProfile, "no_contact").reason == "NO_CONTACT"


def test_transient_ai_failure_is_retried_and_the_profile_comes_back(scout):
    service, sessions = scout
    clock = [utcnow()]
    service.scout.classification.pending.now = lambda: clock[0]

    class FlakyAI:
        calls = []

        def classify(self, profile, local=None, *, model, timeout):
            self.calls.append(profile.username)
            if len(self.calls) == 1:
                raise AITransientError("OpenRouter недоступен.")
            return AIClassificationResult("artist", 88, model)

    service.scout.ai = FlakyAI()
    post = "https://www.instagram.com/p/A2/"
    profiles = {
        "maybe_artist": profile_page("maybe_artist", "new music soon"),
        "clear_artist": profile_page(
            "clear_artist", "Rapper. My new single out now", links=["https://open.spotify.com/c"]
        ),
    }

    def pages(state):
        if state["kind"] == "source":
            return dict(url=state["url"], ready=True, posts=[post])
        if state["kind"] == "post":
            return dict(url=post, ready=True, author="rapdaily", collaborators=list(profiles))
        name = state["url"].rstrip("/").split("/")[-1]
        if FlakyAI.calls:
            clock[0] += timedelta(minutes=10)  # the pending retry is due at the next step
        return profiles[name]

    job, state, visited = run_pages(
        service, {"scout_methods": ["posts"], "scout_ai_mode": "uncertain"}, pages
    )
    # AI down: local result stands (skipped), the retry answers, the profile is re-checked
    # from the AI cache without another AI call.
    assert FlakyAI.calls == ["maybe_artist", "maybe_artist"]
    assert [url for kind, url in visited if kind == "profile"].count(
        "https://www.instagram.com/maybe_artist/"
    ) == 2
    assert any("AI ответил после повтора" in notice for notice in state["notices"])
    with sessions() as session:
        lead = session.scalar(select(Lead).where(Lead.username == "maybe_artist"))
        row = session.get(LeadScoutProfile, lead.id)
        assert (row.profile_type, row.profile_decided_by, row.ai_confidence) == (
            "artist",
            "local+ai",
            88,
        )
    detail = service.call("leads.detail", {"id": lead.id})
    assert detail["classification"]["decided_by"] == "local+ai"


def test_already_processed_profiles_are_skipped_and_sources_cycle(scout):
    service, sessions = scout
    other = "https://www.instagram.com/beatsdaily/"
    with sessions.begin() as session:
        memory.mark_profile(session, "known_artist", "rapdaily", "post", "lead")

    def pages(state):
        if state["kind"] == "source":
            return dict(
                url=state["url"],
                ready=True,
                posts=[f"https://www.instagram.com/p/{state['url'][-5:-1]}/"],
            )
        if state["kind"] == "post":
            source = "rapdaily" if "ily" in state["url"] else "beatsdaily"
            return dict(
                url=state["url"],
                ready=True,
                author=source,
                collaborators=["known_artist"],
            )
        raise AssertionError("no profile should be opened")

    service.call(
        "settings.save",
        {
            "scout_sources_per_run": 1,
            "scout_methods": ["posts"],
            "profiles_per_hour": 0,
        },
    )
    service.call("scout.source_add", {"values": [SOURCE, other]})
    first = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    assert service.call("capture.state", {"id": first})["url"] == SOURCE
    while (state := service.call("capture.state", {"id": first}))["status"] == "running":
        service.call("scout.commit_internal", {"id": first, "snapshot": pages(state)})
    events = service.call("scout.events", {"job_id": first})
    assert any(
        e["type"] == "scout:profile-skipped" and e["payload"]["reason"] == "ALREADY_PROCESSED"
        for e in events
    )
    # The batch (one source) ran dry below the goal: the same run took the next source.
    state = service.call("capture.state", {"id": first})
    assert "Источники пачки закончились, следующие: beatsdaily." in state["notices"]
    assert any("закончились: найдено" in notice for notice in state["notices"])
    rows = {row["username"]: row for row in service.call("scout.source_list", {})}
    for name in ("rapdaily", "beatsdaily"):
        assert rows[name]["status"] == "done" and rows[name]["last_scanned_at"]
    # Both were read: the next run waits for the cooldown.
    with pytest.raises(ValueError, match="кулдауна"):
        service.call("scout.start_internal", {"profile_id": ACCOUNT})
    service.call("scout.source_update", {"url": other, "enabled": False})
    assert not {row["username"]: row for row in service.call("scout.source_list", {})}[
        "beatsdaily"
    ]["enabled"]
    service.call("scout.source_remove", {"url": other})
    assert [row["username"] for row in service.call("scout.source_list", {})] == ["rapdaily"]


def test_pause_stop_and_rate_limit_events(scout):
    service, _ = scout
    service.call("settings.save", {"scout_methods": ["posts"]})
    service.call("scout.source_add", {"values": [SOURCE]})
    job = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    service.call("jobs.control", {"id": job, "action": "pause"})
    service.call("jobs.control", {"id": job, "action": "resume"})
    service.call("capture.error_internal", {"id": job, "reason": "rate_limited"})
    service.call("jobs.control", {"id": job, "action": "cancel"})
    types = [event["type"] for event in service.call("scout.events", {"job_id": job})]
    assert types == [
        "scout:run-started",
        "scout:paused",
        "scout:resumed",
        "scout:error",
        "scout:cancelled",
    ]
    error = service.call("scout.events", {"job_id": job})[3]["payload"]
    assert (error["reason"], error["kind"], error["run_id"]) == ("RATE_LIMITED", "rate_limit", job)
    assert {row["username"]: row for row in service.call("scout.source_list", {})}["rapdaily"][
        "status"
    ] == "stopped"


POST = "https://www.instagram.com/p/P1/"


def start_profile_run(service, author="artist123", profile_id=ACCOUNT):
    service.call(
        "settings.save",
        {"profiles_per_hour": 0, "scout_methods": ["posts"], "scout_profile_type": "everyone"},
    )
    service.call("scout.source_add", {"values": [SOURCE]})
    job = service.call("scout.start_internal", {"profile_id": profile_id})["id"]
    service.call(
        "scout.commit_internal", {"id": job, "snapshot": dict(url=SOURCE, ready=True, posts=[POST])}
    )
    service.call(
        "scout.commit_internal",
        {"id": job, "snapshot": dict(url=POST, ready=True, author=author, collaborators=[])},
    )
    return job


def test_profile_is_read_from_its_page(scout):
    service, sessions = scout
    job = start_profile_run(service)
    state = service.call("capture.state", {"id": job})
    assert state["kind"] == "profile" and state["access"] == "navigate" and state["args"] is None
    page = profile_page("artist123", "Rapper. new single out now", followers=2600)
    service.call("scout.commit_internal", {"id": job, "snapshot": page})
    state = service.call("capture.state", {"id": job})
    assert state["status"] == "completed" and state["stats"]["resolver"]["browser"] == 1
    with sessions() as session:
        lead = session.scalar(select(Lead).where(Lead.username == "artist123"))
        assert lead.followers == 2600 and lead.bio == "Rapper. new single out now"
    log = next(
        e["payload"]["log"]
        for e in service.call("scout.events", {"job_id": job})
        if e["type"] == "scout:lead-created"
    )
    assert "[ProfileResolver][@artist123]" in log and "API" not in log


def test_not_found_is_skipped_with_its_reason(scout):
    service, sessions = scout
    job = start_profile_run(service, author="gone_user")
    gone = dict(url="https://www.instagram.com/gone_user/", ready=True, unavailable=True)
    service.call("scout.commit_internal", {"id": job, "snapshot": gone})
    assert service.call("capture.state", {"id": job})["status"] == "completed"
    with sessions() as session:
        assert session.get(ScoutProcessedProfile, "gone_user").reason == "PROFILE_NOT_FOUND"


def test_cached_profile_needs_no_page(scout):
    service, sessions = scout
    job = start_profile_run(service)
    page = profile_page("artist123", "Rapper. new single out now", followers=2600)
    service.call("scout.commit_internal", {"id": job, "snapshot": page})
    with sessions.begin() as session:
        session.delete(session.get(ScoutProcessedProfile, "artist123"))
        session.get(ScoutSource, SOURCE).last_scanned_at = None
    with sessions.begin() as session:
        for row in session.scalars(select(ScoutProcessedPost)):
            session.delete(row)
    job = start_profile_run(service)
    state = service.call("capture.state", {"id": job})
    assert state["access"] == "none" and state["wait_seconds"] == 0
    service.call(
        "scout.commit_internal", {"id": job, "snapshot": dict(url=state["url"], ready=True)}
    )
    state = service.call("capture.state", {"id": job})
    assert state["status"] == "completed" and state["stats"]["resolver"]["cache"] == 1


def test_next_batches_never_repeat_a_source_of_the_same_run(scout):
    service, _ = scout
    sources = [f"https://www.instagram.com/source_{n}/" for n in range(3)]
    service.call(
        "settings.save",
        {
            "scout_sources_per_run": 2,
            "scout_skip_recent_sources": False,
            "scout_methods": ["posts"],
            "profiles_per_hour": 0,
        },
    )
    service.call("scout.source_add", {"values": sources})
    job = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    opened = []
    while (state := service.call("capture.state", {"id": job}))["status"] == "running":
        opened.append(state["url"])
        service.call(
            "scout.commit_internal", {"id": job, "snapshot": dict(url=state["url"], ready=True)}
        )
    # Without a cooldown the rotation wraps around; each source is still read once.
    assert opened == sources
    assert state["status"] == "completed"


def test_parallel_accounts_never_read_the_same_source(scout):
    service, _ = scout
    sources = [f"https://www.instagram.com/source_{n}/" for n in range(3)]
    service.call(
        "settings.save",
        {"scout_sources_per_run": 1, "scout_methods": ["posts"], "profiles_per_hour": 0},
    )
    service.call("scout.source_add", {"values": sources})
    first = service.call("scout.start_internal", {"profile_id": ACCOUNT})["id"]
    second = service.call("scout.start_internal", {"profile_id": "b" * 32})["id"]
    opened = {first: [], second: []}

    def step(job):
        state = service.call("capture.state", {"id": job})
        if state["status"] != "running":
            return False
        opened[job].append(state["url"])
        service.call(
            "scout.commit_internal", {"id": job, "snapshot": dict(url=state["url"], ready=True)}
        )
        return True

    # The second account still reads source_1 when the first runs out of its batch.
    assert step(first)
    while step(second) | step(first):
        pass
    assert opened[first] == [sources[0], sources[2]] and opened[second] == [sources[1]]
