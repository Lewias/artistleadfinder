"""The exact chat command queues individual messages, then uses the normal worker."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import select
from test_assistant import app as assistant_app
from test_assistant import assistant, reply, run, text, tool
from test_outreach import Clock, add_lead, campaign, drive

from artist_lead_finder.assistant import public_web
from artist_lead_finder.models import (
    AssistantTask,
    CampaignRecipient,
    Conversation,
    Lead,
    Message,
    OutboundMessageJob,
    OutreachCampaign,
)
from artist_lead_finder.outreach import reasons
from artist_lead_finder.outreach.senders import sent_counts

app = assistant_app

COMMAND = (
    "Сначала посмотри страницу https://example.com/, затем подбери биты из моей папки "
    "и 4 новым артистам из базы рассылы напиши разные сообщения. Дождись окончания рассылки."
)


def test_one_chat_run_combines_web_beats_and_outreach_and_waits_for_the_worker(app, monkeypatch):
    service, sessions, root = app
    folder = root / "Beats"
    folder.mkdir()
    (folder / "dark trap 142bpm.wav").touch()
    monkeypatch.setattr(
        public_web, "read_page", lambda url: {"url": url, "text": "New dark trap sound."}
    )
    sender = service.call("browser.create", {"name": "WORK"})["id"]
    clock = Clock()
    service.outreach.now = clock
    service.outreach.window_open = lambda profile_id: profile_id == sender
    monkeypatch.setattr(service.chromium, "is_open", lambda profile_id: profile_id == sender)
    service.call("settings.save", {"outreach_daily_limit_per_sender": 12})
    facts = {
        "artist_a": ("A", "Just released a melodic rap EP.", "melodic rap"),
        "artist_b": ("B", "Recording Detroit rap in Michigan.", "detroit rap"),
        "artist_c": ("C", "Working on a dark trap mixtape.", "trap"),
        "artist_d": ("D", "UK drill artist booking studio sessions.", "drill"),
    }
    messages = [
        {"username": "artist_a", "text": "Hey A, are you picking beats for the next melodic EP?"},
        {"username": "artist_b", "text": "B, are you recording over Detroit-style production?"},
        {"username": "artist_c", "text": "What direction are you taking on the dark trap tape, C?"},
        {"username": "artist_d", "text": "D, are your next sessions for the UK drill project?"},
    ]
    review_names = [f"needs_review_{index}" for index in range(6)]
    review = [add_lead(sessions, name) for name in review_names]
    blocked = add_lead(sessions, "do_not_contact")
    historic = add_lead(sessions, "already_contacted")
    old_id = campaign(service, review, [sender])
    with sessions.begin() as session:
        old = session.get(OutreachCampaign, old_id)
        old.status = "cancelled"
        old_recipients = session.scalars(
            select(CampaignRecipient).where(CampaignRecipient.campaign_id == old_id)
        )
        for old_recipient in old_recipients:
            old_recipient.status = "failed"
            old_recipient.needs_review = True
            old_recipient.failure_reason = reasons.SEND_ERROR
        session.get(Lead, blocked).do_not_contact = True
        conversation = Conversation(lead_id=historic, sender_account_id=sender)
        session.add(conversation)
        session.flush()
        for index in range(8):
            session.add(
                Message(
                    conversation_id=conversation.id,
                    direction="outbound",
                    type="initial",
                    sender_account_id=sender,
                    sent_at=clock() - timedelta(hours=1, minutes=index),
                )
            )
        for username, (name, bio, genre) in facts.items():
            session.add(
                Lead(
                    platform="instagram",
                    username=username,
                    display_name=name,
                    bio=bio,
                    primary_genre=genre,
                    lead_score=95,
                )
            )
    unused = [f"unused_{index}" for index in range(38)]
    original = [*facts, *review_names, "do_not_contact", "already_contacted", *unused]
    assert len(original) == 50
    service.call(
        "outreach.workspace_update",
        {"usernames": original, "messages": ["Существующий шаблон"], "sender_ids": [sender]},
    )
    helper, model = assistant(
        app,
        [
            reply(tool("web_read", url="https://example.com/")),
            reply(tool("beat_catalog", query="trap")),
            reply(tool("outreach_candidates", count=4)),
            reply(tool("propose_outreach", enabled=True)),
            reply(tool("outreach_send_batch", messages=messages)),
            reply(tool("outreach_send_batch", messages=messages)),
            reply(tool("wait_for_outreach", campaign_id=old_id + 1)),
            reply(text("Отправлено четыре персональных сообщения."), stop="end_turn"),
        ],
        authorize=lambda effect: (
            effect["current_request"] == COMMAND
            and effect["proposed_effect"]["tool"] == "outreach_send_batch"
            and effect["proposed_effect"]["input"]["count"] == 4
        ),
    )
    helper.task_workspace({"path": str(folder)})
    helper.ask({"text": COMMAND})
    helper.thread.join(10)
    assert not helper.running()
    state = helper.state({})
    assert state["agent"]["task"]["status"] == "waiting", state["agent"]
    assert state["agent"]["task"]["waiting_kind"] == "outreach"
    first = model.requests[0]
    assert {
        "web_read",
        "beat_catalog",
        "outreach_candidates",
        "outreach_send_batch",
        "crm_search",
        "instagram_read_thread",
    } <= {spec["name"] for spec in first["tools"]}
    beats = json.loads(model.requests[2]["messages"][-1]["content"][0]["content"])
    assert beats["files"][0]["path"] == "dark trap 142bpm.wav"
    candidates = json.loads(model.requests[3]["messages"][-1]["content"][0]["content"])
    assert candidates["eligible"] == 42
    assert {item["username"] for item in candidates["artists"][:4]} == set(facts)
    assert {item["username"] for item in candidates["artists"]} <= set(facts) | set(unused)
    assert candidates["artists"][0]["bio"] == facts["artist_a"][1]
    assert model.requests[4]["messages"][-1]["content"][0]["is_error"]
    started = json.loads(model.requests[-1]["messages"][-1]["content"][0]["content"])
    assert started["queued"] == 4 and started["sent"] == 0
    campaign_id = started["id"]
    assert state["agent"]["task"]["waiting_for"] == campaign_id
    assert helper.task_tick({}) == {"resumed": False}
    assert {"kind": "tool", "text": f"Рассылка №{campaign_id}. В очереди 4, отправлено 0"} in state[
        "items"
    ]
    with sessions() as session:
        task = session.scalar(select(AssistantTask))
        assert task.outreach_campaign_id == campaign_id
        assert len(list(session.scalars(select(OutreachCampaign)))) == 2
        jobs = list(
            session.scalars(
                select(OutboundMessageJob).where(OutboundMessageJob.campaign_id == campaign_id)
            )
        )
        assert [job.body for job in jobs] == [item["text"] for item in messages]

    handed = drive(service, clock)
    assert [(job["args"]["username"], job["args"]["text"]) for job in handed] == [
        (item["username"], item["text"]) for item in messages
    ]
    workspace = service.call("outreach.workspace", {})
    assert [item["username"] for item in workspace["usernames"]] == original
    assert workspace["messages"] == ["Существующий шаблон"]
    assert workspace["campaign"]["sent_count"] == 4
    assert all(item["status"] == "review" for item in workspace["usernames"][4:10])
    assert workspace["usernames"][-1]["status"] == "new"
    with sessions() as session:
        assert sent_counts(session, [sender], clock())[sender] == 12
    assert helper.task_tick({}) == {"resumed": True}
    helper.thread.join(10)
    state = helper.state({})
    assert state["agent"]["task"]["status"] == "done"
    result = json.loads(model.requests[-1]["messages"][-1]["content"][0]["content"])
    assert result["status"] == "completed" and result["sent_count"] == 4


@pytest.mark.parametrize(
    "question",
    [
        "Подготовь сообщения 4 артистам из списка рассылки",
        "Напиши тексты 4 артистам из списка рассылки",
        "Не отправляй 4 артистам из списка рассылки",
        "Отправь 4 артистам из списка рассылки, но сначала покажи тексты",
        "Отправь 4 артистам из CRM",
    ],
)
def test_drafts_and_other_sources_do_not_authorize_personalized_outreach(app, question):
    _, sessions, _ = app
    helper, model = assistant(
        app,
        [
            reply(
                tool(
                    "outreach_send_batch",
                    messages=[
                        {"username": f"artist{index}", "text": f"Hi {index}"} for index in range(4)
                    ],
                )
            ),
            reply(text("Отправка не выполнена."), stop="end_turn"),
        ],
        authorize=lambda _effect: False,
    )
    state = run(helper, question)
    assert state["agent"]["task"]["status"] == "done"
    assert "полномочий" in model.requests[-1]["messages"][-1]["content"][0]["content"]
    with sessions() as session:
        assert not list(session.scalars(select(OutreachCampaign)))
