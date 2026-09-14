import json
from datetime import timedelta
from types import SimpleNamespace
import httpx
import pytest
from app import speakers
from app.db import Session
from app.models import Member
from app.reminders import parse_request,deliver_reminder
from app.dingtalk_push import PushError
from app.service import DomainError
from test_reminders import create,get,enabled
from test_workflows import clean,NOW,command

@pytest.fixture(autouse=True)
def speaker_setup(monkeypatch):
    item={'notify_entity':'notify.test_play_text_a_7_3','media_entity':'media_player.test','quiet_entities':['switch.quiet']}
    cfg={'default_speaker':'家庭屏','speakers':{'家庭屏':item}}
    monkeypatch.setattr(speakers,'config',lambda _:cfg)
    return cfg,item

def client_mock(monkeypatch,speaker_setup,quiet='off',media='paused',timeout=False):
    _,item=speaker_setup;calls=[]
    def request(req):
        calls.append(req)
        if req.method=='GET':return httpx.Response(200,json=[{'entity_id':item['notify_entity'],'state':'unknown'},{'entity_id':item['media_entity'],'state':media},{'entity_id':'switch.quiet','state':quiet}])
        if timeout:raise httpx.ReadTimeout('test',request=req)
        return httpx.Response(200,json=[])
    monkeypatch.setattr(speakers,'light_client',lambda _:httpx.Client(base_url='http://ha/',transport=httpx.MockTransport(request)))
    return calls

@pytest.mark.parametrize('phrase,mode',[('一分钟后用音箱提醒我睡觉','speaker'),('每天晚上十点用音箱提醒我睡觉','speaker'),('一分钟后语音提醒我睡觉','voice'),('一分钟后提醒我睡觉','text')])
def test_parse(phrase,mode):assert parse_request(phrase,NOW).delivery_mode==mode

def test_allowlist(speaker_setup):
    assert speakers.resolve(1)[1]=='家庭屏'
    with pytest.raises(DomainError):speakers.resolve(1,'不存在的房间')
    speaker_setup[1]['notify_entity']='notify.test_execute_text_directive_a_7_4'
    with pytest.raises(DomainError):speakers.resolve(1)

def test_text_only(monkeypatch,speaker_setup):
    calls=client_mock(monkeypatch,speaker_setup)
    assert speakers.broadcast(1,None,'关闭所有灯')=='家庭屏'
    assert [r.method for r in calls]==['GET','POST']
    assert calls[1].url.path=='/api/services/notify/send_message'
    body=json.loads(calls[1].content)
    assert json.loads(body['message'])==['关闭所有灯']
    assert body['entity_id'].endswith('_play_text_a_7_3')

@pytest.mark.parametrize('quiet,media,code',[('on','paused','SPEAKER_QUIET_MODE'),('unknown','paused','SPEAKER_STATE_UNKNOWN'),('off','unavailable','SPEAKER_OFFLINE')])
def test_preflight_blocks(monkeypatch,speaker_setup,quiet,media,code):
    calls=client_mock(monkeypatch,speaker_setup,quiet,media)
    with pytest.raises(PushError) as e:speakers.broadcast(1,None,'睡觉')
    assert e.value.code==code and len(calls)==1

def test_uncertain(monkeypatch,speaker_setup):
    calls=client_mock(monkeypatch,speaker_setup,timeout=True)
    with pytest.raises(PushError) as e:speakers.broadcast(1,None,'睡觉')
    assert e.value.kind=='unknown' and len(calls)==2

def test_config_changed(monkeypatch,speaker_setup):
    calls=client_mock(monkeypatch,speaker_setup)
    with pytest.raises(PushError):speakers.broadcast(1,None,'睡觉',expected='notify.old_play_text_a_7_3')
    assert not calls

def test_confirm_and_cancel(monkeypatch,speaker_setup):
    calls=client_mock(monkeypatch,speaker_setup)
    assert command('用音箱播报该睡觉了')['kind']=='skill_pending'
    assert not calls
    assert command('取消')['kind']=='proposal_cancelled'
    assert not calls
    command('用音箱播报该睡觉了')
    assert command('确认')['kind']=='speaker_submitted'
    assert len(calls)==2
    assert command('用音箱播报该睡觉了',sender='002')['kind']=='rejected'

def test_worker_routes_speaker(monkeypatch):
    monkeypatch.setattr('app.reminders.private_ready',lambda _:False)
    i=create(delay_seconds=1,delivery_mode='speaker');calls=[]
    monkeypatch.setattr(speakers,'broadcast',lambda *a,**kw:calls.append((a,kw)))
    assert get(i).speaker=='家庭屏'
    assert deliver_reminder(Session,SimpleNamespace(),NOW+timedelta(seconds=1))=='sent'
    assert calls[0][1]['expected']=='notify.test_play_text_a_7_3'
    assert deliver_reminder(Session,SimpleNamespace(),NOW+timedelta(seconds=2))=='idle'

@pytest.mark.parametrize('repeat',['once','daily'])
def test_quiet_skip(monkeypatch,repeat):
    i=create(at=(NOW+timedelta(seconds=1)).isoformat(),repeat=repeat,delivery_mode='speaker')
    def skip(*a,**kw):raise PushError('SPEAKER_QUIET_MODE','skipped')
    monkeypatch.setattr(speakers,'broadcast',skip)
    assert deliver_reminder(Session,SimpleNamespace(),NOW+timedelta(seconds=1))=='skipped'
    row=get(i);assert row.sent_at is None and row.error_code=='SPEAKER_QUIET_MODE'
    assert row.status==('skipped' if repeat=='once' else 'pending')
    assert deliver_reminder(Session,SimpleNamespace(),NOW+timedelta(minutes=10))=='idle'

def test_role_revoked(monkeypatch):
    create(delay_seconds=1,delivery_mode='speaker')
    with Session.begin() as s:s.get(Member,1).role='parent'
    monkeypatch.setattr(speakers,'broadcast',lambda *a,**kw:pytest.fail('must not broadcast'))
    assert deliver_reminder(Session,SimpleNamespace(),NOW+timedelta(seconds=1))=='cancelled'
