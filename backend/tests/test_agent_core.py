from unittest.mock import patch
from datetime import datetime,timezone,timedelta
from app.db import Session
from app.agent_context import context_for
from app.family_context import family_background
from app import adaptive_rules as a
from test_workflows import clean
from test_dashboard import client,login,HEADERS

def test_shared_identity_and_memory(client):
    login(client);path='/dashboard/families/1/agent-memory'
    assert client.put(path,headers=HEADERS,json={'profile':{'departure':'周一07:20'}}).status_code==200
    with Session() as s:
        from app.models import Member
        voice=context_for(s,1);chat=context_for(s,1,actor=s.get(Member,1),channel='dingtalk')
        assert voice['memory']==chat['memory'] and '07:20' in voice['memory']
        assert voice['speaker']['member_id'] is None and chat['speaker']['member_id']==1
        assert '07:20' not in context_for(s,2)['memory']
    assert client.delete(path,headers=HEADERS).status_code==200
    assert family_background(1)==''

def test_memory_auth(client):
    path='/dashboard/families/1/agent-memory'
    assert client.get(path,headers=HEADERS).status_code==401
    login(client)
    assert client.put(path,json={'profile':{}}).status_code==403
    assert client.get('/dashboard/families/999/agent-memory',headers=HEADERS).status_code==404

def test_rule_lifecycle_and_no_shadow_audio(client):
    login(client);base='/dashboard/families/1/adaptive-rules'
    p={'name':'测试出门','cues':['爸爸','出发'],'message':'检查水杯','start_hour':0,'end_hour':23,'cooldown_minutes':30}
    r=client.post(base,headers=HEADERS,json=p).json();key=r['id'];url=base+'/'+key
    assert client.post(url+'/status',headers=HEADERS,json={'status':'active'}).status_code==422
    assert client.post(url+'/status',headers=HEADERS,json={'status':'shadow'}).status_code==200
    clock=datetime(2026,9,14,0,0,tzinfo=timezone.utc)
    with patch.object(a,'broadcast',return_value='音箱') as speaker:
        assert a.process(1,'爸爸准备出发','shadow1',clock)['status']=='shadow';speaker.assert_not_called()
        assert client.post(url+'/status',headers=HEADERS,json={'status':'active'}).status_code==200
        for i in range(3):
            event=a.process(1,'爸爸准备出发','live'+str(i),clock+timedelta(hours=i+1))
            assert event['status']=='submitted'
            feedback=client.post(url+'/feedback',headers=HEADERS,json={'request_id':'live'+str(i),'value':'irrelevant'})
        assert feedback.json()['status']=='paused'
        assert a.process(1,'爸爸准备出发','paused',clock+timedelta(hours=5)) is None
        assert speaker.call_count==3
    p['message']='检查书包'
    assert client.put(url,headers=HEADERS,json=p).json()['version']==2
    restored=client.post(url+'/status',headers=HEADERS,json={'status':'rollback'}).json()
    assert restored['policy']['message']=='检查水杯' and restored['status']=='shadow'

def test_rule_scope_and_conditional(client):
    login(client);r=client.post('/dashboard/families/1/adaptive-rules',headers=HEADERS,json={'name':'出门测试','cues':['爸爸','出发'],'message':'检查水杯'}).json()
    assert client.post('/dashboard/families/2/adaptive-rules/'+r['id']+'/status',headers=HEADERS,json={'status':'shadow'}).status_code==404
