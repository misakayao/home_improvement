import json
from types import SimpleNamespace
from unittest.mock import patch
import httpx
import pytest
from app.llm import extract_model
from test_workflows import clean, command, count
from app.models import Event, Task

CHILD=SimpleNamespace(id=1,name='二宝',aliases=['老二'])
CONFIG=json.dumps({'base_url':'https://test.invalid/v1','api_key':'test-only','model':'test'})


@pytest.mark.parametrize('content,finish,ok', [
    ('{"intent":"event","child_id":1,"topic":"午睡"}','stop',True),
    ('{"intent":"event","child_id":999,"topic":"午睡"}','stop',False),
    ('{"intent":"event","child_id":1,"topic":"午睡","execute":"approve"}','stop',False),
    ('{"intent":"clarify","child_id":null,"topic":"其他"}','stop',False),
    ('not json','stop',False),
    ('{"intent":"event","child_id":1,"topic":"午睡"}','length',False)])
def test_schema_and_child_validation(content,finish,ok):
    response=httpx.Response(200,json={'choices':[{'finish_reason':finish,'message':{'content':content}}]},request=httpx.Request('POST','https://test.invalid'))
    with patch('app.llm.Path.read_text',return_value=CONFIG),patch('app.llm.httpx.post',return_value=response):
        parsed,_=extract_model('二宝今天中午没睡着',[CHILD])
        assert (parsed is not None)==ok
        if ok: assert parsed[2]=='二宝今天中午没睡着'


def test_timeout_no_event():
    with patch('app.llm.Path.read_text',return_value=CONFIG),patch('app.llm.httpx.post',side_effect=httpx.ReadTimeout('test')):
        assert extract_model('二宝没睡着',[CHILD])[0] is None


def test_model_proposal_never_confirms(monkeypatch):
    monkeypatch.setenv('LLM_ENABLED','1')
    with patch('app.service.extract_model',return_value=((CHILD,'午睡','二宝今天中午没睡着'),None)) as model:
        r=command('二宝今天中午没睡着',message='llm-once')
        assert r['kind']=='event_pending' and count(Task)==0
        assert command('二宝今天中午没睡着',message='llm-once')==r
        model.assert_called_once()
    assert count(Event)==1
