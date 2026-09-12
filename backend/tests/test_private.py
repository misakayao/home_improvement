from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app, authenticate
from app.models import Family, Member, Task, Receipt
from app.db import Session
from test_workflows import clean, command, count


@pytest.fixture
def client():
    app.dependency_overrides[authenticate]=lambda:None
    try:
        with TestClient(app) as c:yield c
    finally:app.dependency_overrides.clear()


def private(c,text,sender='001',message='m1',conversation='private-chat'):
    return c.post('/v1/private-commands',json={'text':text,'sender_id':sender,'message_id':message,'conversation_id':conversation})


@pytest.mark.parametrize('sender',['001','002','003'])
def test_all_active_roles_get_group_capabilities(client,sender):
    assert private(client,'家庭信息',sender).json()['reply']==command('家庭信息',sender=sender)['reply']


def test_private_write_query_completion_and_duplicate(client):
    first=private(client,'新建待办 二宝 | 整理书包 | 24').json()
    assert first['kind']=='task_created'
    assert private(client,'新建待办 二宝 | 整理书包 | 24').json()==first
    assert count(Task)==1
    assert first['resource_id'] in private(client,'待办',message='query').json()['reply']
    assert private(client,'完成任务 '+first['resource_id'],message='done').json()['kind']=='task_completed'


def test_roles_not_promoted(client):
    assert private(client,'打开客厅灯',sender='003').json()['kind']=='rejected'
    assert private(client,'入群申请',sender='003').status_code==403
    assert private(client,'关闭提醒',sender='003',message='push').json()['kind']=='rejected'


def test_unknown_and_inactive_denied(client):
    assert private(client,'家庭信息',sender='unknown').status_code==403
    with Session.begin() as s:
        s.scalar(select(Member).where(Member.sender_id=='001')).active=False
    assert private(client,'家庭信息').status_code==403
    assert count(Receipt)==0


def test_multi_family_requires_explicit_selection(client):
    with Session.begin() as s:
        family=Family(name='另一个家庭',conversation_id='other-group');s.add(family);s.flush()
        fid=family.id
        s.add(Member(family_id=fid,sender_id='001',name='甲',role='parent',active=True))
    assert private(client,'家庭信息').json()['kind']=='family_selection_required'
    assert count(Receipt)==0
    assert '另一个家庭' in private(client,f'家庭 F{fid} | 家庭信息').json()['reply']
    assert private(client,'家庭 F999 | 家庭信息',message='bad').status_code==403
    assert private(client,f'家庭 F{fid} | 入群申请',message='role').status_code==403


def test_message_namespace_and_payload_conflict(client):
    command('家庭信息',message='m1')
    assert private(client,'帮助').status_code==200
    assert private(client,'家庭信息').status_code==409
    assert private(client,'家庭信息',conversation='another-private-chat').status_code==200
    assert count(Receipt)==3


def test_conversation_and_model_path(client,monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')
    with patch('app.assistant.model_turn',return_value={'answer':'你好，我在。'}) as model:
        assert private(client,'你好').json()['reply']=='你好，我在。'
        model.assert_called_once()
    assert private(client,'清空对话',message='reset').json()['kind']=='conversation_reset'


def test_service_auth_still_required():
    with TestClient(app) as c:
        assert private(c,'家庭信息').status_code==401


def test_private_natural_task_confirmation(client,monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')
    with patch('app.assistant.model_turn',return_value={'skill':'task_create','args':{'child':'二宝','title':'准备书包','hours':24}}):
        assert private(client,'帮我记个准备书包的待办').json()['kind']=='skill_pending'
    assert count(Task)==0
    first=private(client,'确认',message='confirm').json()
    assert first['kind']=='task_created' and count(Task)==1
    assert private(client,'确认',message='confirm').json()==first


def test_private_device_routes_same_as_group(client):
    with patch('app.devices.handle',return_value={'reply':'模拟灯具回读 on','kind':'device_completed','resource_id':None}) as handle:
        assert private(client,'打开客厅灯').json()['kind']=='device_completed'
        assert handle.call_args.args[2].role=='admin'
        assert handle.call_args.args[3]=='打开客厅灯'
