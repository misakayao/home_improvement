import pytest
from sqlalchemy import select
from app.db import Session
from app.models import Event, Task, Child
from test_workflows import clean, command, count, make_rule


@pytest.mark.parametrize('report,topic', [
    ('二宝今天中午没睡着','午睡'), ('老二昨晚醒了三次','睡眠'),
    ('二宝今天喝了半杯水','饮食'), ('二宝今天没有大便','排便'),
    ('二宝今天咳嗽了两次','身体状况')])
def test_natural_preserves_report(report, topic):
    r=command(report)
    assert r['kind']=='event_pending'
    with Session() as s:
        e=s.scalar(select(Event))
        assert e.fact==report and e.topic==topic and e.status=='pending_confirmation'
    assert count(Task)==0
    assert command('确认事件 '+r['resource_id'])['kind']=='event_confirmed'


@pytest.mark.parametrize('report', [
    '今天没睡着', '二宝', '二宝怎么没睡着？', '二宝明天要午睡',
    '如果二宝没睡着', '二宝可能没睡着', '帮我确认二宝午睡',
    '二宝不听话不睡觉', '二宝吃完饭没睡着', '二宝画了一幅画',
    '二宝'+ '睡'*1000])
def test_ambiguous_no_write(report):
    assert command(report)['kind']=='clarification_needed'
    assert count(Event)==0 and count(Task)==0


def test_two_children_no_write():
    with Session.begin() as s:s.add(Child(family_id=1,name='大宝',aliases=['老大']))
    assert command('大宝和二宝今天没睡着')['kind']=='clarification_needed'
    assert count(Event)==0


def test_natural_idempotent_and_cancel():
    a=command('二宝今天中午没睡着',message='natural-duplicate')
    assert command('二宝今天中午没睡着',message='natural-duplicate')==a
    assert count(Event)==1
    assert command('取消事件 '+a['resource_id'])['kind']=='event_cancelled'
    assert count(Task)==0


def test_natural_waits_for_confirmation_before_rule_task():
    make_rule()
    r=command('二宝今天中午没睡着')
    assert count(Task)==0
    assert command('确认事件 '+r['resource_id'],sender='003')['kind']=='rejected'
    assert count(Task)==0
    command('确认事件 '+r['resource_id'])
    assert count(Task)==1
