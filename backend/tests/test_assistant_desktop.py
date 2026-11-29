"""The chat uses Agent Desktop refs from its own window and latest snapshot."""

import json

from test_assistant import app as assistant_app
from test_assistant import assistant, reply, run, text, tool

from artist_lead_finder.assistant import service

app = assistant_app


def test_chat_can_observe_act_and_verify_without_reusing_refs(app, monkeypatch, tmp_path):
    binary = tmp_path / "agent-desktop"
    binary.touch()
    monkeypatch.setattr(service, "desktop_executable", lambda: binary)
    helper, model = assistant(
        app,
        [
            reply(tool("desktop_windows", app="Editor")),
            reply(tool("desktop_snapshot", window_id="w-10")),
            reply(tool("desktop_action", action="set_value", ref="@invented:e2", text="draft")),
            reply(tool("desktop_action", action="set_value", ref="@window:e1", text="draft")),
            reply(tool("desktop_action", action="click", ref="@window:e1")),
            reply(tool("desktop_snapshot", window_id="w-10")),
            reply(text("Проверил поле."), stop="end_turn"),
        ],
    )
    calls = []
    value = ""

    def native(*arguments, stdin=None):
        nonlocal value
        calls.append((arguments, stdin))
        if arguments[0] == "list-windows":
            return [{"id": "w-10", "pid": 10, "app_name": "Editor", "title": "Untitled"}]
        if arguments[0] == "snapshot":
            assert arguments[1:3] == ("--window-id", "w-10")
            return {
                "tree": {
                    "role": "edit",
                    "ref_id": "@window:e1",
                    "name": "Draft",
                    "value": value,
                },
            }
        assert arguments[:3] == ("set-value", "@window:e1", "--stdin")
        value = stdin
        return {"disposition": {"delivery": "delivered_verified", "retry": "never"}}

    monkeypatch.setattr(helper.desktop, "_run", native)
    state = run(helper, "В окне Editor заполни поле Draft текстом draft.")
    assert state["agent"]["task"]["status"] == "done"
    assert value == "draft"
    assert [args[0] for args, _stdin in calls].count("set-value") == 1
    assert all(args[0] != "click" for args, _stdin in calls)
    assert len(model.authorization_requests) == 2
    request = model.authorization_requests[0]
    effect = json.loads(request["messages"][0]["content"][0]["text"])["proposed_effect"]
    assert effect == {
        "tool": "desktop_access",
        "input": {"app": "Editor", "window": "Untitled"},
    }
    assert model.requests[3]["messages"][-1]["content"][0]["is_error"]
    assert model.requests[5]["messages"][-1]["content"][0]["is_error"]
    checked = json.loads(model.requests[-1]["messages"][-1]["content"][0]["content"])
    assert checked["nodes"][0]["value"] == "draft"
