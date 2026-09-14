from datetime import timedelta
from unittest.mock import patch
from types import SimpleNamespace
import pytest
from sqlalchemy import select
from app.db import Session
from app.models import Reminder,Member,Family
from app.skills import ReminderArgs,ReminderID,Empty,validated
from app.reminders import perform,deliver_reminder,due_time,parse_request
from app.dingtalk_push import PushError
from app.service import DomainError
from test_workflows import clean,command,NOW

@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')
    monkeypatch.setattr('app.reminders.private_ready',lambda _:True)

def create(**kw):
    with Session.begin() as s:
        r=perform(s,s.get(Family,1),s.get(Member,1),'reminder_create',ReminderArgs(content='睡觉',**kw),NOW)
        return int(r['resource_id'][1:])

def get(i):
    with Session() as s:return s.get(Reminder,i)

@pytest.mark.parametrize('seconds',[1,60,3600,86400,31536000])
def test_units(seconds):
    i=create(delay_seconds=seconds)
    assert get(i).due_at==NOW+timedelta(seconds=seconds)

def test_absolute_beijing_and_invalid_dates():
    i=create(at='2026-09-10T07:00:00')
    assert get(i).due_at.isoformat()=='2026-09-09T23:00:00+00:00'
    for value in ['yesterday','2020-01-01T07:00:00']:
        with pytest.raises((DomainError,ValueError)):due_time(ReminderArgs(content='x',at=value),NOW)
    for args in [{},{'delay_seconds':0},{'delay_seconds':1,'at':'2026-09-10T07:00:00'}]:
        with pytest.raises(ValueError):ReminderArgs(content='x',**args)

def test_confirmation_dedup_and_cancel():
    with patch('app.assistant.model_turn',return_value={'skill':'reminder_create','args':{'delay_seconds':60,'content':'睡觉'}}):
        assert command('一分钟之后提醒我睡觉')['kind']=='skill_pending'
    with Session() as s:assert s.scalar(select(Reminder)) is None
    r=command('确认',message='one-reminder')
    assert command('确认',message='one-reminder')==r
    assert get(int(r['resource_id'][1:])).due_at==NOW+timedelta(seconds=60)
    with patch('app.assistant.model_turn',return_value={'skill':'reminder_cancel','args':{'reminder_id':r['resource_id']}}):
        assert command('取消提醒 '+r['resource_id'])['kind']=='skill_pending'
    assert command('确认')['kind']=='reminder_cancelled'

def test_delivery_due_persisted_exact_once():
    i=create(delay_seconds=60);calls=[]
    sender=SimpleNamespace(send_private=lambda *args:calls.append(args))
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=59))=='idle'
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=60))=='sent'
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=61))=='idle'
    assert len(calls)==1 and calls[0][0]=='001' and '睡觉' in calls[0][1]
    assert get(i).status=='sent'

@pytest.mark.parametrize('repeat,days',[('daily',1),('weekly',7)])
def test_repeat_skips_missed_occurrences(repeat,days):
    i=create(delay_seconds=60,repeat=repeat)
    clock=NOW+timedelta(days=20,seconds=60)
    assert deliver_reminder(Session,SimpleNamespace(send_private=lambda *a:True),clock)=='sent'
    item=get(i)
    assert item.status=='pending' and item.due_at>clock
    assert item.due_at<=clock+timedelta(days=days)
    assert deliver_reminder(Session,SimpleNamespace(send_private=lambda *a:True),clock)=='idle'

def test_uncertain_not_resent():
    i=create(delay_seconds=1)
    def uncertain(*a):raise PushError('DELIVERY_UNCERTAIN','unknown')
    assert deliver_reminder(Session,SimpleNamespace(send_private=uncertain),NOW+timedelta(seconds=1))=='unknown'
    assert deliver_reminder(Session,SimpleNamespace(send_private=uncertain),NOW+timedelta(minutes=10))=='idle'
    assert get(i).status=='unknown'

def test_retry_bounded_and_interrupted():
    i=create(delay_seconds=1)
    def retry(*a):raise PushError('CONNECT_FAILED','retry')
    sender=SimpleNamespace(send_private=retry)
    for second,expected in [(1,'retry'),(31,'retry'),(61,'failed')]:
        assert deliver_reminder(Session,sender,NOW+timedelta(seconds=second))==expected
    assert get(i).attempts==3
    j=create(delay_seconds=1)
    with Session.begin() as s:
        item=s.get(Reminder,j);item.status='sending';item.available_at=NOW
    assert deliver_reminder(Session,sender,NOW+timedelta(seconds=1))=='idle'
    assert get(j).status=='unknown'

def test_ownership_cancel_and_membership():
    i=create(delay_seconds=1)
    with Session.begin() as s:
        with pytest.raises(DomainError):perform(s,s.get(Family,1),s.get(Member,2),'reminder_cancel',ReminderID(reminder_id=f'M{i}'),NOW)
        result=perform(s,s.get(Family,1),s.get(Member,2),'reminders_list',Empty(),NOW)
        assert f'M{i}' not in result['reply']
        s.get(Member,1).active=False
    assert deliver_reminder(Session,SimpleNamespace(send_private=lambda *a:pytest.fail('must not send')),NOW+timedelta(seconds=1))=='cancelled'

def test_missing_private_configuration(monkeypatch):
    monkeypatch.setattr('app.reminders.private_ready',lambda _:False)
    with pytest.raises(DomainError):create(delay_seconds=60)

@pytest.mark.parametrize('phrase,seconds',[('一分钟之后提醒我睡觉',60),('两小时后提醒我休息',7200),('30秒后提醒我看锅',30),('三天后提醒我取快递',259200),('1.5小时后提醒我休息',5400)])
def test_natural_relative_without_model(phrase,seconds):
    with patch('app.assistant.model_turn') as model:
        r=command(phrase)
        assert r['kind']=='skill_pending';model.assert_not_called()
    assert parse_request(phrase,NOW).delay_seconds==seconds

@pytest.mark.parametrize('phrase,repeat,hour',[('每天晚上十点提醒我睡觉','daily',22),('明早七点提醒我出门','once',7),('每周一上午9:30提醒我开会','weekly',9)])
def test_natural_absolute(phrase,repeat,hour):
    from datetime import datetime
    args=parse_request(phrase,NOW)
    assert args.repeat==repeat
    assert datetime.fromisoformat(args.at).hour==hour
