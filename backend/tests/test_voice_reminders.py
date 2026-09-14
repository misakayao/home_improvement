import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch
import httpx
import pytest
from app.db import Session
from app.models import Reminder
from app.reminders import parse_request,deliver_reminder
from app.skills import ReminderArgs,preview
from app.dingtalk_push import DingTalkSender,PushError
from test_reminders import create,get,enabled
from test_workflows import clean,NOW

@pytest.mark.parametrize('phrase,mode',[('一分钟后语音提醒我睡觉','voice'),('每天晚上十点用语音提醒我睡觉','voice'),('一分钟后提醒我睡觉','text'),('一分钟后文字提醒我睡觉','text'),('一分钟后提醒我研究语音提醒我这个句式','text')])
def test_delivery_mode_parser(phrase,mode):
    args=parse_request(phrase,NOW);assert args.delivery_mode==mode
    assert ('语音消息' if mode=='voice' else '文字消息') in preview('reminder_create',args.model_dump())

def test_voice_length_limit():
    with pytest.raises(ValueError):ReminderArgs(delay_seconds=60,content='字'*181,delivery_mode='voice')
    assert ReminderArgs(delay_seconds=60,content='字'*500).delivery_mode=='text'

def test_worker_routes_voice_only():
    i=create(delay_seconds=1,delivery_mode='voice');calls=[]
    sender=SimpleNamespace(send_private=lambda *a:pytest.fail('unexpected text'),send_private_voice=lambda *a:calls.append(a))
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=1))=='sent'
    assert len(calls)==1 and calls[0][0]=='001' and '睡觉' in calls[0][1]
    assert get(i).delivery_mode=='voice'
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=2))=='idle'

def test_voice_failure_does_not_claim_sent():
    i=create(delay_seconds=1,delivery_mode='voice')
    def fail(*a):raise PushError('VOICE_SYNTHESIS_FAILED')
    assert deliver_reminder(Session,SimpleNamespace(send_private_voice=fail),NOW+timedelta(seconds=1))=='failed'
    assert get(i).status=='failed' and get(i).sent_at is None

def test_voice_uncertain_delivery_not_repeated():
    i=create(delay_seconds=1,delivery_mode='voice');calls=[]
    def fail(*a):calls.append(a);raise PushError('DELIVERY_UNCERTAIN','unknown')
    sender=SimpleNamespace(send_private_voice=fail)
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=1))=='unknown'
    assert deliver_reminder(Session,sender,NOW+timedelta(minutes=10))=='idle'
    assert len(calls)==1 and get(i).status=='unknown'

def context_files(path,*a,**kw):
    return json.dumps({'mode':'business','allowed_sender_ids':['001'],'allowed_conversation_ids':['g']} if str(path).endswith('settings.json') else {'client_id':'robot','client_secret':'test'})

def test_upload_then_send_audio():
    sender=DingTalkSender();sender.token='test-token';sender.expires=float('inf')
    with patch('app.dingtalk_push.Path.read_text',context_files),patch('app.voice_tts.synthesize',return_value=(b'OggS-test',2500)),patch('app.dingtalk_push.httpx.post',side_effect=[httpx.Response(200,json={'errcode':0,'media_id':'test-media'}),httpx.Response(200,json={'processQueryKey':'accepted'})]) as post:
        assert sender.send_private_voice('001','睡觉')
        assert post.call_count==2
        assert post.call_args_list[0].kwargs['params']['type']=='voice'
        payload=post.call_args_list[1].kwargs['json']
        assert payload['msgKey']=='sampleAudio' and payload['userIds']==['001']
        assert json.loads(payload['msgParam'])=={'mediaId':'test-media','duration':'2500'}

def test_no_synthesis_for_unauthorized_recipient():
    with patch('app.dingtalk_push.Path.read_text',context_files),patch('app.voice_tts.synthesize') as tts:
        with pytest.raises(PushError):DingTalkSender().send_private_voice('other','hi')
        tts.assert_not_called()

def test_upload_rejection_never_sends():
    sender=DingTalkSender();sender.token='test-token';sender.expires=float('inf')
    with patch('app.dingtalk_push.Path.read_text',context_files),patch('app.voice_tts.synthesize',return_value=(b'OggS-test',2000)),patch('app.dingtalk_push.httpx.post',return_value=httpx.Response(200,json={'errcode':400,'errmsg':'test'})) as post:
        with pytest.raises(PushError):sender.send_private_voice('001','hi')
        assert post.call_count==1
