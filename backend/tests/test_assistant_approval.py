"""The chat pauses at local approval without consulting a second model."""

import json
from hashlib import sha256

import pytest
from test_assistant import JAY, assistant, reply, text, tool
from test_assistant import app as assistant_app

from artist_lead_finder.assistant.service import system_prompt
from artist_lead_finder.errors import UserError

app = assistant_app


def test_system_prompt_matches_the_local_approval_flow():
    prompt = system_prompt()
    assert 'Подтверждение в чате не заменяй текстовым «да»' in prompt
    assert 'без дополнительного вопроса или кнопки' not in prompt
    assert 'без дополнительного вопроса и кнопки' not in prompt


def state_after_worker(helper):
    helper.thread.join(10)
    assert not helper.running()
    state = helper.state({})
    assert not state['error']
    return state['agent']['task']


def test_catalog_write_waits_for_an_exact_click_but_reading_does_not(app):
    service, _, _ = app
    reading = tool('app_read', method='dashboard.get', params_json='{}')
    params = {'crm': 'email', 'name': 'QA Local',
              'channels': [{'kind': 'email', 'value': 'qa@example.invalid'}]}
    writing = tool('propose_app_action', method='crm.save', params_json=json.dumps(params),
                   summary='Добавить тестовый контакт')
    helper, model = assistant(
        app, [reply(reading), reply(writing), reply(text('Готово'), stop='end_turn')]
    )
    helper.ask({'text': 'Прочитай сводку и добавь QA Local в CRM Email.'})
    task = state_after_worker(helper)
    assert task['status'] == 'waiting'
    assert len(model.requests) == 2
    approval = task['approval']
    assert approval['title'] and approval['tool'] == 'propose_app_action'
    assert approval['params']['method'] == 'crm.save'
    assert approval['params']['params'] == params
    assert service.call('crm.list', {'crm': 'email'})['counts']['all'] == 0
    assert helper.task_tick({}) == {'resumed': False}
    with pytest.raises(UserError, match='устарело'):
        helper.task_approval({'id': task['id'], 'approval_id': 'wrong', 'approved': True})
    decision = {'id': task['id'], 'approval_id': approval['id'], 'approved': True}
    helper.task_approval(decision)
    assert state_after_worker(helper)['status'] == 'done'
    assert service.call('crm.list', {'crm': 'email', 'search': 'QA Local'})['counts']['all'] == 1
    with pytest.raises(UserError, match='устарело'):
        helper.task_approval(decision)


def test_rejected_file_write_does_not_touch_the_workspace(app):
    _, _, project = app
    file = project / 'notes.txt'
    file.write_bytes(b'before')
    edit = tool('file_edit', path='notes.txt', revision=sha256(b'before').hexdigest(),
                old_text='before', new_text='after')
    helper, model = assistant(app, [reply(edit), reply(text('Отменено'), stop='end_turn')])
    helper.task_workspace({'path': str(project)})
    helper.ask({'text': 'Исправь notes.txt.'})
    task = state_after_worker(helper)
    assert task['status'] == 'waiting' and file.read_bytes() == b'before'
    approval = task['approval']
    assert approval['tool'] == 'file_edit' and approval['params']['new_text'] == 'after'
    assert approval['params']['workspace'] == str(project.resolve())
    helper.task_approval({'id': task['id'], 'approval_id': approval['id'], 'approved': False})
    assert state_after_worker(helper)['status'] == 'done'
    assert file.read_bytes() == b'before'
    result = model.requests[-1]['messages'][-1]['content'][0]
    assert result['is_error'] and 'отклонил' in result['content']


def test_replaced_attachment_needs_a_new_approval_and_never_uses_the_old_click(app):
    service, _, project = app
    audio = project / 'beat.wav'
    audio.write_bytes(b'old audio')
    send = tool('send_imessage', handle=JAY, text='Бит', reason='', attachments=['beat.wav'])
    helper, _ = assistant(app, [reply(send), reply(text('Не отправлено'), stop='end_turn')])
    helper.task_workspace({'path': str(project)})
    helper.ask({'text': 'Подготовь iMessage с beat.wav.'})
    task = state_after_worker(helper)
    first = task['approval']['id']
    audio.write_bytes(b'changed audio after the preview')
    helper.task_approval({'id': task['id'], 'approval_id': first, 'approved': True})
    waiting = state_after_worker(helper)
    assert waiting['status'] == 'waiting'
    second = waiting['approval']['id']
    assert first != second
    assert not service.imessage.state()['active']
    helper.task_approval({'id': task['id'], 'approval_id': second, 'approved': False})
    assert state_after_worker(helper)['status'] == 'done'
    assert not service.imessage.state()['active']


def test_proxy_password_is_not_in_the_local_approval_preview(app):
    service, _, _ = app
    proxy = {'scheme': 'http', 'host': 'proxy.example.invalid', 'port': 8080,
             'username': 'fixture-user', 'password': 'fixture-private-password'}
    proposal = tool('browser_account_create', name='Test proxy', proxy_json=json.dumps(proxy))
    helper, _ = assistant(app, [reply(proposal), reply(text('Готово'), stop='end_turn')])
    helper.ask({'text': 'Создай тестовый профиль.'})
    task = state_after_worker(helper)
    assert task['status'] == 'waiting' and not service.call('browser.list', {})
    approval = task['approval']
    assert proxy['password'] not in json.dumps(approval)
    assert approval['params']['proxy']['host'] == proxy['host']
    assert approval['params']['proxy']['password_set'] is True
    helper.task_approval({'id': task['id'], 'approval_id': approval['id'], 'approved': True})
    assert state_after_worker(helper)['status'] == 'done'
    [profile] = service.call('browser.list', {})
    assert service.browser_sessions.read(profile['id'])['proxy'] == proxy
