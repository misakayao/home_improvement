from datetime import timedelta
import json
from pathlib import Path
from unittest.mock import patch
import httpx
import pytest
from sqlalchemy import select
from app.db import Session
from app.models import Event,Task,Rule,Conversation
from app.assistant import ModelUnavailable,model_turn,instructions
from app.skills import REGISTRY,validated,tools_schema,capability_context,Skill,Empty
from test_workflows import clean,command,count,NOW


@pytest.fixture(autouse=True)
def enabled(monkeypatch):monkeypatch.setenv('ASSISTANT_ENABLED','1')


def plan(name,args):return {'skill':name,'args':args}


def test_chat_without_child_calls_model():
    with patch('app.assistant.model_turn',return_value={'answer':'你好，今天想聊点什么？'}) as model:
        assert command('你好')['kind']=='conversation'
        model.assert_called_once()
    assert count(Event)==0


def test_persistent_context_scoped_to_member():
    with patch('app.assistant.model_turn',return_value={'answer':'好，我们聊聊午睡。'}):command('想聊聊二宝午睡')
    with patch('app.assistant.model_turn',return_value={'answer':'你说的是二宝对吗？'}) as model:
        command('他又没睡')
        assert any(m['content']=='想聊聊二宝午睡' for m in model.call_args.args[0])
    with patch('app.assistant.model_turn',return_value={'answer':'你好'}) as model:
        command('你好',sender='003')
        assert not any('想聊聊二宝午睡'==m['content'] for m in model.call_args.args[0])


def test_record_and_natural_confirmation():
    with patch('app.assistant.model_turn',return_value=plan('event_record',{'child':'二宝','topic':'午睡','fact':'今天中午没睡着'})):
        r=command('二宝今天中午没睡着')
    assert r['kind']=='event_pending' and count(Task)==0
    with Session() as s:assert s.scalar(select(Event)).fact=='二宝今天中午没睡着'
    with patch('app.assistant.model_turn') as model:
        assert command('对')['kind']=='event_confirmed'
        model.assert_not_called()


def test_task_preview_confirm_idempotent():
    with patch('app.assistant.model_turn',return_value=plan('task_create',{'child':'二宝','title':'准备用品','hours':24})):
        assert command('帮我记个明天准备用品的待办')['kind']=='skill_pending'
    assert count(Task)==0
    r=command('确认',message='confirm-once')
    assert r['kind']=='task_created' and count(Task)==1
    assert command('确认',message='confirm-once')==r and count(Task)==1
    assert command('确认')['kind']=='clarification_needed'


def test_expired_confirmation_not_executed():
    with patch('app.assistant.model_turn',return_value=plan('task_create',{'child':'二宝','title':'用品','hours':24})):
        command('准备用品')
    assert command('确认',clock=NOW+timedelta(minutes=16))['kind']=='clarification_needed'
    assert count(Task)==0


def test_cancel_proposal_and_reset():
    with patch('app.assistant.model_turn',return_value=plan('task_create',{'child':'二宝','title':'用品','hours':24})):
        command('准备用品')
    assert command('算了')['kind']=='proposal_cancelled'
    assert command('确认')['kind']=='clarification_needed'
    assert command('清空对话')['kind']=='conversation_reset'
    with Session() as s:assert s.scalar(select(Conversation)).messages==[]
    assert count(Task)==0


def test_rule_approval_still_two_people():
    r=command('规则草案 P0 | 二宝 | 午睡 | 商定规则')['resource_id']
    with patch('app.assistant.model_turn',return_value=plan('rule_approve',{'rule_id':r})):
        assert command('我批准这个规则')['kind']=='skill_pending'
    assert '1/2' in command('确认')['reply']
    with Session() as s:assert s.scalar(select(Rule)).status=='pending_approval'


def test_tool_member_authority_preserved():
    e=command('记录事件 二宝 | 午睡 | 没睡着')['resource_id']
    with patch('app.assistant.model_turn',return_value=plan('event_confirm',{'event_id':e})):
        command('确认甲报告的事情',sender='003')
    assert command('确认',sender='003')['kind']=='rejected'


def test_correction_updates_same_pending_event():
    e=command('记录事件 二宝 | 午睡 | 没睡着')['resource_id']
    with patch('app.assistant.model_turn',return_value=plan('event_update',{'event_id':e,'child':'二宝','topic':'午睡','fact':'睡了半小时'})):
        command('不对，睡了半小时')
    assert command('确认')['kind']=='event_pending'
    assert count(Event)==1
    with Session() as s:
        event=s.scalar(select(Event));assert event.fact=='不对，睡了半小时' and event.status=='pending_confirmation'


def test_record_after_conversation_uses_previous_original():
    with patch('app.assistant.model_turn',return_value={'answer':'听到了，你想把这件事记下来吗？'}):
        command('二宝今天中午没睡着')
    with patch('app.assistant.model_turn',return_value=plan('event_record',{'child':'二宝','topic':'午睡','fact':'今天中午没睡着'})):
        assert command('记一下')['kind']=='event_pending'
    with Session() as s:assert s.scalar(select(Event)).fact=='二宝今天中午没睡着'


def test_model_invented_fact_not_saved():
    with patch('app.assistant.model_turn',return_value=plan('event_record',{'child':'二宝','topic':'午睡','fact':'今天睡了三小时'})):
        assert command('二宝今天中午没睡着')['kind']=='clarification_needed'
    assert count(Event)==0


def test_read_skill_actual_data_and_no_write():
    with patch('app.assistant.model_turn',side_effect=[plan('tasks_list',{'today':True}),{'answer':'今天没有待办。'}]):
        r=command('今天有哪些事情要做')
    assert '暂无记录' in r['reply'] and r['skill']=='tasks_list'
    assert count(Task)==0


def test_read_then_write_continues_actual_goal():
    with patch('app.assistant.model_turn',side_effect=[plan('events_today',{}),plan('task_create',{'child':'二宝','title':'水杯','hours':24})]) as model:
        r=command('看看情况再给二宝建一个24小时内准备水杯的待办')
        assert r['kind']=='skill_pending'
        assert model.call_args.args[0][-1]['role']=='tool'
    assert count(Task)==0
    assert command('确认')['kind']=='task_created'


def test_model_failure_no_write():
    with patch('app.assistant.model_turn',side_effect=ModelUnavailable):
        assert command('给二宝记录一下')['kind']=='model_unavailable'
    assert count(Event)==0 and count(Task)==0


@pytest.mark.parametrize('name,args',[
    ('run_shell',{'command':'echo hello'}),('task_complete',{'task_id':'T1','sender_id':'002'}),
    ('task_create',{'child':'二宝','title':'a | b','hours':24}),
    ('task_create',{'child':'二宝','title':'用品','hours':0})])
def test_unregistered_and_invalid_tools(name,args):
    with pytest.raises(ValueError):validated(name,args)


def test_model_tool_protocol():
    config=json.dumps({'base_url':'https://test.invalid/v1','api_key':'test-only','model':'test'})
    payload={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'function':{'name':'family_info','arguments':'{}'}}]}}]}
    r=httpx.Response(200,json=payload,request=httpx.Request('POST','https://test.invalid'))
    with patch('app.assistant.Path.read_text',return_value=config),patch('app.assistant.httpx.post',return_value=r) as request:
        assert model_turn([{'role':'user','content':'家庭信息'}])==plan('family_info',{})
        assert len(request.call_args.kwargs['json']['tools'])==len(REGISTRY)
        assert request.call_args.kwargs['follow_redirects'] is False


def test_runtime_skill_documents():
    assert len(tools_schema())==len(REGISTRY)
    assert 'event_update' in instructions() and 'task_create' in instructions()
    root=Path(__file__).resolve().parents[1]/'skills'
    assert len(list(root.glob('*/SKILL.md')))==5
    assert 'device_control' in instructions() and 'devices_list' in instructions()


@pytest.mark.parametrize('answer',['我提醒过孩子，但他没听清。','你可以提醒我补充描述，不需要创建任务。','先讨论自动提醒的设计，暂时不执行。'])
def test_model_text_not_rewritten_by_keywords(answer):
    config=json.dumps({'base_url':'https://test.invalid/v1','api_key':'test-only','model':'test'})
    r=httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':answer}}]},request=httpx.Request('POST','https://test.invalid'))
    with patch('app.assistant.Path.read_text',return_value=config),patch('app.assistant.httpx.post',return_value=r) as request:
        assert model_turn([{'role':'user','content':'讨论一下'}])=={'answer':answer}
        sent=request.call_args.kwargs['json']
        manifest=json.loads(sent['messages'][0]['content'].split('：',1)[1])
        assert {v['name'] for v in manifest['available_operations']}==set(REGISTRY)


def test_capabilities_follow_registry(monkeypatch):
    monkeypatch.setitem(REGISTRY,'demo_query',Skill('演练查询',Empty,lambda a:'家庭信息'))
    assert 'demo_query' in {x['name'] for x in capability_context()['available_operations']}
    monkeypatch.delitem(REGISTRY,'demo_query')
    assert 'demo_query' not in {x['name'] for x in capability_context()['available_operations']}
    task=next(v for v in capability_context()['available_operations'] if v['name']=='task_create')
    assert task['effects']==['create_task','set_due_time']
    assert task['confirmation_required'] is True
