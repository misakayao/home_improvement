import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, func
from app.db import Session, engine
from app.models import Family, Member, Child, Event, Task, Rule, Receipt, Audit
from app.service import handle_command, AccessDenied, IdempotencyConflict
from app.worker import tick
from app.main import app

NOW=datetime(2026,9,9,8,0,tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def clean():
    assert os.environ['DB_NAME']=='family_os_test', 'Tests must never reset the live database'
    with engine.begin() as c:
        c.execute(text('TRUNCATE families, members, children, rules, approvals, events, tasks, command_receipts, audit_log RESTART IDENTITY CASCADE'))
    with Session.begin() as s:
        f=Family(name='测试家庭',conversation_id='group-test');s.add(f);s.flush()
        s.add_all([Member(family_id=f.id,sender_id='001',name='甲',role='admin',decision_maker=True,active=True),
                   Member(family_id=f.id,sender_id='002',name='乙',role='parent',decision_maker=True,active=True),
                   Member(family_id=f.id,sender_id='003',name='丙',role='caregiver',decision_maker=False,active=True),
                   Child(family_id=f.id,name='二宝',aliases=['老二'])])
    yield


def command(text_,sender='001',message=None,group='group-test',clock=NOW):
    with Session.begin() as s:
        return handle_command(s,{'message_id':message or str(uuid.uuid4()),'conversation_id':group,'sender_id':sender,'text':text_},clock)


def count(model):
    with Session() as s:return s.scalar(select(func.count()).select_from(model))


def make_rule(priority='P1',topic='午睡'):
    r=command(f'规则草案 {priority} | 二宝 | {topic} | 已商定规则')['resource_id']
    command('批准规则 '+r);command('批准规则 '+r,sender='002')
    return r


def test_event_confirmation_and_manual_task():
    e=command('记录事件 老二 | 午睡 | 今天中午没睡着')['resource_id']
    assert command(f'生成待办 {e} | 确认作息 | 24')['kind']=='rejected'
    assert command('确认事件 '+e)['kind']=='event_confirmed'
    assert count(Task)==0
    t=command(f'生成待办 {e} | 晚上确认作息 | 24')['resource_id']
    assert command(f'生成待办 {e} | 其他内容 | 24')['resource_id']==t
    assert count(Task)==1
    assert t in command('待办')['reply']
    assert command('完成任务 '+t)['kind']=='task_completed'
    assert '暂无记录' in command('待办')['reply']


def test_idempotent_same_message():
    a=command('记录事件 二宝 | 午睡 | 没睡着',message='same')
    b=command('记录事件 二宝 | 午睡 | 没睡着',message='same')
    assert a==b and count(Event)==1 and count(Receipt)==1


def test_idempotency_conflict():
    command('记录事件 二宝 | 午睡 | A',message='same')
    with pytest.raises(IdempotencyConflict):command('记录事件 二宝 | 午睡 | B',message='same')
    assert count(Event)==1


def test_concurrent_duplicate_is_single_event():
    with ThreadPoolExecutor(max_workers=5) as pool:
        results=list(pool.map(lambda _:command('记录事件 二宝 | 午睡 | 测试并发',message='concurrent'),range(5)))
    assert len({x['resource_id'] for x in results})==1
    assert count(Event)==1


def test_confirmation_only_by_reporter():
    e=command('记录事件 二宝 | 午睡 | 待确认',sender='003')['resource_id']
    assert command('确认事件 '+e)['kind']=='rejected'
    assert command('确认事件 '+e,sender='003')['kind']=='event_confirmed'


def test_cancel_prevents_confirmation():
    e=command('记录事件 二宝 | 午睡 | 待确认')['resource_id']
    command('取消事件 '+e)
    assert command('确认事件 '+e)['kind']=='info'
    with Session() as s:assert s.get(Event,int(e[1:])).status=='cancelled'


@pytest.mark.parametrize('priority,expected_hours',[('P0',0),('P1',24),('P2',None)])
def test_active_rule_task_policy(priority,expected_hours):
    make_rule(priority)
    e=command('记录事件 二宝 | 午睡 | 已发生')['resource_id'];command('确认事件 '+e)
    with Session() as s:
        t=s.scalar(select(Task))
        if expected_hours is None:assert t is None
        else:assert t.due_at==NOW+timedelta(hours=expected_hours)


def test_single_person_cannot_activate_p0():
    r=command('规则草案 P0 | 二宝 | 外出 | 成人陪同')['resource_id']
    assert '1/2' in command('批准规则 '+r)['reply']
    assert '1/2' in command('批准规则 '+r)['reply']
    with Session() as s:assert s.get(Rule,int(r[1:])).status=='pending_approval'
    assert command('批准规则 '+r,sender='003')['kind']=='rejected'
    assert '已生效' in command('批准规则 '+r,sender='002')['reply']


def test_revision_requires_new_votes_and_stale_version_rejected():
    first=make_rule()
    second=command('修订规则 '+first+' | 修改后的标准')['resource_id']
    assert '1/2' in command('批准规则 '+second)['reply']
    third=command('修订规则 '+second+' | 最新标准')['resource_id']
    assert command('批准规则 '+second,sender='002')['kind']=='rejected'
    with Session() as s:assert s.get(Rule,int(first[1:])).status=='active'
    command('批准规则 '+third);command('批准规则 '+third,sender='002')
    with Session() as s:
        assert s.get(Rule,int(first[1:])).status=='superseded'
        assert s.get(Rule,int(third[1:])).status=='active'


def test_temporary_expiry_restores_long_term_matching():
    permanent=make_rule()
    temp=command('临时规则 P1 | 二宝 | 午睡 | 2026-09-09 17:00 | 临时安排')['resource_id']
    e=command('记录事件 二宝 | 午睡 | 记录')['resource_id'];command('确认事件 '+e)
    with Session() as s:assert s.get(Event,int(e[1:])).rule_id==int(temp[1:])
    later=NOW+timedelta(hours=2)
    e2=command('记录事件 二宝 | 午睡 | 过期后',clock=later)['resource_id'];command('确认事件 '+e2,clock=later)
    with Session() as s:assert s.get(Event,int(e2[1:])).rule_id==int(permanent[1:])
    with Session.begin() as s:tick(s,later)
    with Session() as s:assert s.get(Rule,int(temp[1:])).status=='expired'


def test_temporary_cannot_override_p0():
    make_rule('P0')
    assert command('临时规则 P1 | 二宝 | 午睡 | 2026-09-09 17:00 | 新安排')['kind']=='rejected'
    assert count(Rule)==1


@pytest.mark.parametrize('bad',['记录事件 未知 | 午睡 | A','记录事件 二宝 | 午睡','新建待办 二宝 | A | -1','临时规则 P1 | 二宝 | 午睡 | 昨天 | A'])
def test_invalid_commands_do_not_write_domain_rows(bad):
    assert command(bad)['kind']=='rejected'
    assert count(Event)==0 and count(Task)==0 and count(Rule)==0


def test_family_and_member_access_isolation():
    with pytest.raises(AccessDenied):command('今日记录',sender='unknown')
    with pytest.raises(AccessDenied):command('今日记录',group='other')
    e=command('记录事件 二宝 | 午睡 | A')['resource_id']
    with Session.begin() as s:
        f=Family(name='另一个家庭',conversation_id='other');s.add(f);s.flush()
        s.add(Member(family_id=f.id,sender_id='001',name='另一个成员',role='admin',decision_maker=True))
    assert command('确认事件 '+e,group='other')['kind']=='rejected'


def test_overdue_worker_and_completion():
    t=command('新建待办 二宝 | 明确任务 | 1')['resource_id']
    later=NOW+timedelta(hours=2)
    with Session.begin() as s:tick(s,later)
    with Session() as s:assert s.get(Task,int(t[1:])).status=='overdue'
    command('完成任务 '+t,clock=later)
    with Session.begin() as s:tick(s,later+timedelta(hours=1))
    with Session() as s:assert s.get(Task,int(t[1:])).status=='done'


def test_today_uses_shanghai_day():
    command('记录事件 二宝 | 午睡 | 今天',clock=NOW)
    command('记录事件 二宝 | 午睡 | 前一天',clock=NOW-timedelta(days=1))
    reply=command('今日记录',clock=NOW)['reply']
    assert '今天' in reply and '前一天' not in reply


def test_api_auth_validation_and_idempotency(tmp_path,monkeypatch):
    p=tmp_path/'key';p.write_text('test-service-key-'+'x'*40);monkeypatch.setenv('SERVICE_KEY_FILE',str(p))
    client=TestClient(app)
    payload={'message_id':'api-message','conversation_id':'group-test','sender_id':'001','text':'记录事件 二宝 | 午睡 | API测试'}
    assert client.post('/v1/commands',json=payload).status_code==401
    headers={'X-Service-Key':p.read_text()}
    a=client.post('/v1/commands',json=payload,headers=headers)
    assert a.status_code==200
    assert client.post('/v1/commands',json=payload,headers=headers).json()==a.json()
    assert count(Event)==1
    payload['text']='不同内容'
    assert client.post('/v1/commands',json=payload,headers=headers).status_code==409
    payload['sender_id']='not-bound'
    assert client.post('/v1/commands',json=payload,headers=headers).status_code==403
    payload['role']='admin'
    assert client.post('/v1/commands',json=payload,headers=headers).status_code==422


def test_audit_has_workflow_not_personal_judgement():
    e=command('记录事件 二宝 | 午睡 | 中午未入睡')['resource_id'];command('确认事件 '+e)
    with Session() as s:
        actions=set(s.scalars(select(Audit.action)).all())
    assert actions=={'event_proposed','event_confirmed'}
