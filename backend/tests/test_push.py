import json
from datetime import timedelta
from unittest.mock import Mock,patch
import httpx
from sqlalchemy import select
from app.db import Session
from app.models import Task,Notification,PushPolicy
from app.notifications import enqueue,deliver_one
from app.dingtalk_push import DingTalkSender,PushError
from test_workflows import clean,command,NOW,count


def setup_task():
    tid=command('新建待办 二宝 | 准备水杯 | 1')['resource_id']
    with Session.begin() as s:s.add(PushPolicy(family_id=1,enabled=True,enabled_at=NOW))
    return int(tid[1:])


def queue(clock=NOW+timedelta(hours=2)):
    with Session.begin() as s:enqueue(s,clock)


def test_due_enqueue_once_and_send_once():
    setup_task();queue();queue()
    assert count(Notification)==1
    sender=Mock()
    assert deliver_one(Session,sender,NOW+timedelta(hours=2))=='sent'
    assert deliver_one(Session,sender,NOW+timedelta(hours=2))=='idle'
    sender.send.assert_called_once()
    assert sender.send.call_args.args[0]=='group-test'


def test_completed_task_cancelled_before_send():
    tid=setup_task();queue();command('完成任务 T'+str(tid))
    sender=Mock()
    assert deliver_one(Session,sender,NOW+timedelta(hours=2))=='cancelled'
    sender.send.assert_not_called()


def test_old_overdue_not_backfilled():
    setup_task()
    with Session.begin() as s:s.scalar(select(PushPolicy)).enabled_at=NOW+timedelta(hours=2)
    queue();assert count(Notification)==0


def test_disable_cancels_pending_and_rejects_caregiver():
    setup_task();queue()
    assert command('关闭提醒',sender='003')['kind']=='rejected'
    assert command('关闭提醒')['kind']=='push_policy'
    with Session() as s:assert s.scalar(select(Notification)).status=='cancelled'


def test_retriable_error_backoff():
    setup_task();queue()
    sender=Mock();sender.send.side_effect=PushError('RATE_LIMIT','retry')
    clock=NOW+timedelta(hours=2)
    assert deliver_one(Session,sender,clock)=='retry'
    assert deliver_one(Session,sender,clock+timedelta(seconds=30))=='idle'
    assert deliver_one(Session,sender,clock+timedelta(seconds=60))=='retry'
    assert deliver_one(Session,sender,clock+timedelta(seconds=180))=='failed'
    assert sender.send.call_count==3


def test_ambiguous_error_not_blindly_retried():
    setup_task();queue()
    sender=Mock();sender.send.side_effect=PushError('DELIVERY_UNCERTAIN','unknown')
    assert deliver_one(Session,sender,NOW+timedelta(hours=2))=='unknown'
    assert deliver_one(Session,sender,NOW+timedelta(hours=3))=='idle'
    assert sender.send.call_count==1


def test_crashed_send_quarantined():
    setup_task();queue()
    with Session.begin() as s:
        n=s.scalar(select(Notification));n.status='sending';n.available_at=NOW
    sender=Mock();assert deliver_one(Session,sender,NOW+timedelta(hours=3))=='idle'
    with Session() as s:assert s.scalar(select(Notification)).status=='unknown'
    sender.send.assert_not_called()


def test_sender_allowlist_and_protocol():
    settings=json.dumps({'mode':'business','allowed_conversation_ids':['group-test'],'allowed_sender_ids':['001']})
    credentials=json.dumps({'client_id':'fake-client','client_secret':'fake-secret'})
    token=httpx.Response(200,json={'accessToken':'fake-token','expireIn':7200})
    sent=httpx.Response(200,json={'processQueryKey':'fake-receipt'})
    with patch('app.dingtalk_push.Path.read_text',side_effect=[settings,credentials]),patch('app.dingtalk_push.httpx.post',side_effect=[token,sent]) as post:
        assert DingTalkSender().send('group-test','test')
        assert post.call_args.kwargs['json']['openConversationId']=='group-test'
        assert post.call_args.kwargs['follow_redirects'] is False
    with patch('app.dingtalk_push.Path.read_text',return_value=settings),patch('app.dingtalk_push.httpx.post') as post:
        try:DingTalkSender().send('other-group','test')
        except PushError as e:assert e.code=='CONVERSATION_NOT_ALLOWLISTED'
        else:assert False
        post.assert_not_called()
