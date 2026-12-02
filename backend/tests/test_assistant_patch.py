"""Multi-fragment workspace edits through the real agent and a scripted model."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from test_assistant import app as assistant_app
from test_assistant import assistant, reply, run, text, tool

from artist_lead_finder.models import AssistantTask, AssistantTurn

app = assistant_app


def _project(app):
    _, _, root = app
    project = root / "project"
    project.mkdir()
    return project


def _tool_result(request):
    [result] = request["messages"][-1]["content"]
    assert result["type"] == "tool_result"
    return result


def test_file_patch_updates_multiple_fragments_with_one_authorization(app):
    project = _project(app)
    source = project / "settings.toml"
    original = b'\xef\xbb\xbfmode = "draft"\r\nkeep = true\r\nlevel = 1\r\n'
    expected = b'\xef\xbb\xbfmode = "ready"\r\nkeep = true\r\nlevel = 2\r\n'
    source.write_bytes(original)
    args = {
        "path": source.name,
        "revision": sha256(original).hexdigest(),
        "edits": [
            {"old_text": "level = 1", "new_text": "level = 2"},
            {
                "old_text": 'mode = "draft"\nkeep = true',
                "new_text": 'mode = "ready"\nkeep = true',
            },
        ],
    }
    helper, model = assistant(
        app,
        [
            reply(tool("file_read", path=source.name)),
            reply(tool("file_patch", **args)),
            reply(tool("file_read", path=source.name)),
            reply(text("Файл изменён."), stop="end_turn"),
        ],
    )
    helper.task_workspace({"path": str(project)})
    state = run(helper, "Исправь режим и уровень в settings.toml.")
    assert state["agent"]["task"]["status"] == "done"

    read_before = json.loads(_tool_result(model.requests[1])["content"])
    assert read_before["revision"] == args["revision"]
    result = _tool_result(model.requests[2])
    assert not result.get("is_error"), result
    revision = sha256(expected).hexdigest()
    assert json.loads(result["content"]) == {
        "edited": source.name,
        "revision": revision,
        "edit_count": 2,
    }
    assert json.loads(_tool_result(model.requests[3])["content"])["revision"] == revision
    assert source.read_bytes() == expected
    assert set(project.iterdir()) == {source}
    [approval] = model.approvals
    assert approval["tool"] == "file_patch"
    assert approval["params"] == {**args, "workspace": str(project.resolve())}
    spec = next(spec for spec in model.requests[0]["tools"] if spec["name"] == "file_patch")
    assert set(spec["input_schema"]["required"]) == {"path", "revision", "edits"}


def _patch(app, project, path, original, edits, *, authorize=lambda _effect: True):
    call = tool("file_patch", path=path, revision=sha256(original).hexdigest(), edits=edits)
    helper, model = assistant(
        app, [reply(call), reply(text("Готово."), stop="end_turn")], authorize=authorize
    )
    helper.task_workspace({"path": str(project)})
    assert run(helper, "Проверь правки в рабочей папке.")["agent"]["task"]["status"] == "done"
    return _tool_result(model.requests[1]), model.approvals


@pytest.mark.parametrize(
    ("old_text", "error"),
    [("absent", "ровно один раз"), ("repeat", "ровно один раз"), ("irst", "пересекаться")],
    ids=["missing", "ambiguous", "overlap"],
)
def test_file_patch_rolls_back_when_a_later_replacement_is_invalid(app, old_text, error):
    project = _project(app)
    source = project / "notes.txt"
    original = b"first\nrepeat\nrepeat\n"
    source.write_bytes(original)
    result, _ = _patch(
        app, project, source.name, original,
        [{"old_text": "first", "new_text": "ready"}, {"old_text": old_text, "new_text": "x"}],
    )
    assert result["is_error"] and error in result["content"]
    assert source.read_bytes() == original
    assert set(project.iterdir()) == {source}


def test_file_patch_matches_replacements_against_the_same_snapshot(app):
    project = _project(app)
    source = project / "notes.txt"
    original = b"alpha\nbeta\nremove me\n"
    source.write_bytes(original)
    result, _ = _patch(
        app, project, source.name, original,
        [
            {"old_text": "alpha", "new_text": "beta"},
            {"old_text": "beta", "new_text": "alpha"},
            {"old_text": "remove me\n", "new_text": ""},
        ],
    )
    assert not result.get("is_error"), result
    assert source.read_bytes() == b"beta\nalpha\n"


def test_file_patch_rejects_stale_revision(app):
    project = _project(app)
    source = project / "notes.txt"
    current = b"first\nsecond\nExternal edit\n"
    source.write_bytes(current)
    result, _ = _patch(
        app, project, source.name, b"first\nsecond\n",
        [{"old_text": "first", "new_text": "ready"}, {"old_text": "second", "new_text": "done"}],
    )
    assert result["is_error"] and "изменился" in result["content"]
    assert source.read_bytes() == current


def test_file_patch_checks_revision_again_before_replacing(app, monkeypatch):
    project = _project(app)
    source = project / "notes.txt"
    original, external = b"first\nsecond\n", b"Concurrent change\n"
    source.write_bytes(original)
    write_bytes = Path.write_bytes

    def write_with_concurrent_change(path, data):
        size = write_bytes(path, data)
        if path.parent.name.startswith(".verse-edit-"):
            write_bytes(source, external)
        return size

    monkeypatch.setattr(Path, "write_bytes", write_with_concurrent_change)
    result, _ = _patch(
        app, project, source.name, original,
        [{"old_text": "first", "new_text": "ready"}, {"old_text": "second", "new_text": "done"}],
    )
    assert result["is_error"] and "изменился" in result["content"]
    assert source.read_bytes() == external
    assert set(project.iterdir()) == {source}


def test_file_patch_respects_authorization_denial(app):
    project = _project(app)
    source = project / "notes.txt"
    original = b"first\nsecond\n"
    source.write_bytes(original)
    result, requests = _patch(
        app, project, source.name, original,
        [{"old_text": "first", "new_text": "ready"}, {"old_text": "second", "new_text": "done"}],
        authorize=lambda _effect: False,
    )
    assert len(requests) == 1
    assert result["is_error"] and "отклонил действие" in result["content"]
    assert source.read_bytes() == original


@pytest.mark.parametrize(
    "kind", ["parent", "absolute", "hidden", "hidden-directory", "key", "hardlink"],
)
def test_file_patch_cannot_modify_or_reveal_protected_contents(app, kind):
    project = _project(app)
    outside = project.parent / "outside.txt"
    marker = b"private fixture payload"
    original = b"known line\n" + marker
    if kind == "hidden-directory":
        source = project / ".git" / "config.txt"
        source.parent.mkdir()
    elif kind in {"hidden", "key"}:
        source = project / (".env" if kind == "hidden" else "private.pem")
    else:
        source = outside
    source.write_bytes(original)
    link = project / "linked.txt"
    if kind == "hardlink":
        try:
            link.hardlink_to(source)
        except OSError as error:
            pytest.skip(f"Hard links unavailable: {error}")
        path = link.name
    elif kind == "parent":
        path = "../outside.txt"
    elif kind == "absolute":
        path = str(outside)
    else:
        path = source.relative_to(project).as_posix()

    result, _ = _patch(
        app, project, path, original, [{"old_text": "known line", "new_text": "changed"}]
    )
    assert result.get("is_error"), result
    assert marker.decode() not in result["content"]
    assert source.read_bytes() == original
    if kind == "hardlink":
        assert link.samefile(source)


@pytest.mark.parametrize(
    ("edits", "error"),
    [
        ([], "от 1 до 20"),
        ([{"old_text": "x", "new_text": "y"}] * 21, "от 1 до 20"),
        ([{"old_text": "x", "new_text": "y", "path": "other.txt"}], "только old_text"),
        ([{"old_text": "", "new_text": "y"}], "фрагменты текста"),
        ([{"old_text": "first", "new_text": "y"},
          {"old_text": "second", "new_text": "\x00"}], "фрагменты текста"),
        ([{"old_text": "first", "new_text": "a" * 6001},
          {"old_text": "second", "new_text": "b" * 6000}], "Суммарный размер"),
    ],
    ids=["empty", "count", "extra-path", "empty-anchor", "nul", "aggregate"],
)
def test_file_patch_rejects_out_of_bounds_payloads(app, edits, error):
    project = _project(app)
    source = project / "notes.txt"
    original = b"first\nsecond\n"
    source.write_bytes(original)
    result, _ = _patch(app, project, source.name, original, edits)
    assert result["is_error"] and error in result["content"]
    assert source.read_bytes() == original


def test_file_patch_rejects_an_oversized_result_before_any_write(app):
    project = _project(app)
    source = project / "notes.txt"
    original = b"first\nsecond\n".ljust(2_000_000, b" ")
    source.write_bytes(original)
    result, _ = _patch(
        app, project, source.name, original,
        [{"old_text": "first", "new_text": "ready"}, {"old_text": "second", "new_text": "longer!"}],
    )
    assert result["is_error"] and "не больше 2 МБ" in result["content"]
    assert source.read_bytes() == original


def test_file_patch_is_not_replayed_after_an_interruption(app):
    _, sessions, _ = app
    project = _project(app)
    source = project / "notes.txt"
    original = b"first\nsecond\n"
    source.write_bytes(original)
    question = "Исправь обе строки в notes.txt."
    args = {
        "path": source.name,
        "revision": sha256(original).hexdigest(),
        "edits": [
            {"old_text": "first", "new_text": "ready"},
            {"old_text": "second", "new_text": "done"},
        ],
    }
    pending = tool("file_patch", **args)
    with sessions.begin() as session:
        request = AssistantTurn(
            conversation=1, role="user", content=[{"type": "text", "text": question}]
        )
        command = AssistantTurn(conversation=1, role="assistant", content=[pending.model_dump()])
        session.add_all([request, command])
        session.flush()
        task = AssistantTask(
            conversation=1, first_turn_id=request.id, last_turn_id=command.id,
            workspace=str(project), checkpoint={"inflight": pending.id},
        )
        session.add(task)
        session.flush()
        task_id = task.id
    helper, model = assistant(
        app,
        [reply(tool("file_patch", **args)), reply(text("Проверьте файл."), stop="end_turn")],
    )
    helper.call("assistant.task_resume", {"id": task_id})
    assert helper.thread is not None
    helper.thread.join(10)
    assert not helper.running()
    assert helper.state({})["agent"]["task"]["status"] == "done"
    for request in model.requests:
        result = _tool_result(request)
        assert result.get("is_error"), result
        assert "Правка могла сохраниться" in result["content"]
    assert not model.approvals
    assert source.read_bytes() == original
