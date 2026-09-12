from unittest.mock import Mock,patch
from datetime import timedelta
import pytest
import httpx
from sqlalchemy import select
from fastapi.testclient import TestClient
from app.models import JoinRequest,Member,Conversation
from app.db import Session
from app.main import app,authenticate
from app.join import deliver_join
from app.dingtalk_push import DingTalkSender,PushError
from app.service import AccessDenied
from test_workflows import clean,command,count,NOW

def test_application_dedup_and_no_data(monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')
    with patch('app.assistant.model_turn') as model:
        with pytest.raises(AccessDenied):command('家庭信息',sender='new')
        first=command('申请加入 妈妈',sender='new',message='same')
        assert command('申请加入 妈妈',sender='new',message='same')==first
        assert command('申请加入 妈妈',sender='new')['resource_id']==first['resource_id']
        model.assert_not_called()
    assert count(JoinRequest)==1 and count(Conversation)==0
    assert command('申请状态',sender='different')['resource_id'] is None

def test_review_access_and_membership():
    j=command('申请加入 妈妈',sender='new')['resource_id']
    assert command(f'批准加入 {j} | 家长',sender='003')['kind']=='rejected'
    assert command(f'批准加入 {j} | admin')['kind']=='rejected'
    assert command(f'批准加入 {j} | 家长')['kind']=='join_approved'
    with Session() as s:
        m=s.scalar(select(Member).where(Member.sender_id=='new'))
        assert m.active and m.decision_maker and m.role=='parent'
    assert command('家庭信息',sender='new')['kind']=='info'
    command(f'批准加入 {j} | 照护者')
    assert count(Member)==4

def test_reject_does_not_requeue():
    j=command('申请加入 陌生人',sender='new')['resource_id']
    command('拒绝加入 '+j)
    assert 'rejected' in command('申请加入 新名字',sender='new')['reply']
    assert count(Member)==3 and count(JoinRequest)==1

def test_notice_private_once():
    command('申请加入 妈妈',sender='new')
    sender=Mock()
    assert deliver_join(Session,sender,NOW)=='sent'
    assert deliver_join(Session,sender,NOW)=='idle'
    sender.send_private.assert_called_once()
    assert sender.send_private.call_args.args[0]=='001'
    assert '批准加入 J1 | 家长' in sender.send_private.call_args.args[1]
    sender.send.assert_not_called()

def test_notice_retry_and_unknown():
    command('申请加入 妈妈',sender='new')
    sender=Mock();sender.send_private.side_effect=PushError('CONNECT_FAILED','retry')
    assert deliver_join(Session,sender,NOW)=='retry'
    assert deliver_join(Session,sender,NOW)=='idle'
    sender.send_private.side_effect=PushError('UNCERTAIN','unknown')
    assert deliver_join(Session,sender,NOW+timedelta(minutes=1))=='unknown'
    assert deliver_join(Session,sender,NOW+timedelta(minutes=10))=='idle'

def test_private_review_endpoint_and_dynamic_auth():
    j=command('申请加入 妈妈',sender='new')['resource_id']
    app.dependency_overrides[authenticate]=lambda:None
    try:
        with TestClient(app) as c:
            data={'message_id':'private-test','sender_id':'003','conversation_id':'private','text':f'批准加入 {j} | 家长'}
            assert c.post('/v1/private-commands',json=data).status_code==403
            data['sender_id']='001'
            assert c.post('/v1/private-commands',json=data).json()['kind']=='join_approved'
            assert c.post('/v1/members/authorize',json={'conversation_id':'group-test','sender_id':'new'}).json()=={'allowed':True}
            assert c.post('/v1/members/authorize',json={'conversation_id':'other','sender_id':'new'}).json()=={'allowed':False}
            data['text']='家庭信息'
            data['message_id']='private-family-info'
            assert c.post('/v1/private-commands',json=data).json()['kind']=='info'
    finally:app.dependency_overrides.clear()

def test_private_sender_protocol():
    import json
    settings=json.dumps({'mode':'business','allowed_sender_ids':['001'],'allowed_conversation_ids':['group-test']})
    credentials=json.dumps({'client_id':'robot','client_secret':'fixture'})
    sender=DingTalkSender()
    with patch('app.dingtalk_push.Path.read_text',side_effect=[settings,credentials]),patch.object(sender,'access_token',return_value='fixture'),patch('app.dingtalk_push.httpx.post',return_value=httpx.Response(200,json={'processQueryKey':'p'})) as post:
        assert sender.send_private('001','测试')
        assert post.call_args.args[0].endswith('/oToMessages/batchSend')
        assert post.call_args.kwargs['json']['userIds']==['001']
        assert 'openConversationId' not in post.call_args.kwargs['json']
    for payload,kind in [({'processQueryKey':'p','invalidStaffIdList':['001']},'failed'),({'processQueryKey':'p','flowControlledStaffIdList':['001']},'retry')]:
        with patch('app.dingtalk_push.Path.read_text',side_effect=[settings,credentials]),patch.object(sender,'access_token',return_value='fixture'),patch('app.dingtalk_push.httpx.post',return_value=httpx.Response(200,json=payload)),pytest.raises(PushError) as e:
            sender.send_private('001','测试')
        assert e.value.kind==kind

def test_cross_family_and_disabled_member():
    with pytest.raises(AccessDenied):command('申请加入 妈妈',sender='new',group='other')
    with Session.begin() as s:
        s.scalar(select(Member).where(Member.sender_id=='003')).active=False
    assert '停用' in command('申请加入 换名字',sender='003')['reply']
    assert count(JoinRequest)==0

def test_cancel_and_crash():
    j=command('申请加入 妈妈',sender='new')['resource_id']
    command('拒绝加入 '+j)
    sender=Mock()
    assert deliver_join(Session,sender,NOW)=='idle'
    sender.send_private.assert_not_called()
    command('申请加入 爸爸',sender='another')
    with Session.begin() as s:
        item=s.scalar(select(JoinRequest).where(JoinRequest.sender_id=='another'))
        item.notice_status='sending';item.available_at=NOW-timedelta(minutes=1)
    assert deliver_join(Session,sender,NOW)=='idle'
    with Session() as s:
        assert s.scalar(select(JoinRequest).where(JoinRequest.sender_id=='another')).notice_status=='unknown'
    sender.send_private.assert_not_called()
