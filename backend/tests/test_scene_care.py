from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from app import scene_care as c
from app.db import Session
from app.models import SceneState
from test_workflows import clean
from test_dashboard import client,login,HEADERS

NOW=datetime(2026,9,14,23,40,tzinfo=timezone.utc)

def test_explicit_scene_only():
    assert c.classify('宸宸准备出门上学')=='school'
    assert c.classify('准备带优优出门去公园')=='park'
    for text in ['明天带优优出门去公园','如果宸宸准备出门上学','宸宸今天不去学校','宸宸已经去学校了','她说宸宸准备出门上学','准备出门','带优优去了公园']:
        assert c.classify(text) is None

def test_weather_and_already_packed():
    forecast={'status':'ok','dayparts':[{'date':'2026-09-15','label':'早上','rain_max':60}]}
    text=c.make_message('school','宸宸准备出门上学，水杯已经带了',{},forecast,NOW,[])
    assert '书包' in text and '雨衣' in text and '水杯' not in text
    text=c.make_message('park','带优优出门去公园',{}, {'status':'unavailable'}, NOW, ['湿巾'])
    assert '纸尿裤' in text and '防晒' in text and '湿巾' not in text and '天气暂未确认' in text

def test_cooldown_and_restart_persistence():
    with patch.object(c,'weather',return_value={'status':'unavailable'}),patch.object(c,'get_settings',return_value={}),patch.object(c,'broadcast',return_value='家庭屏') as speak:
        a=c.process(1,'宸宸准备出门上学','a',NOW)
        assert a['status']=='submitted'
        assert c.process(1,'宸宸准备出门上学','b',NOW+timedelta(minutes=1))['status']=='cooldown'
        assert c.process(1,'宸宸准备出门上学','a',NOW)['status']=='submitted'
        assert speak.call_count==1
        assert c.process(2,'宸宸准备出门上学','c',NOW) is None

def test_uncertain_delivery_not_retried():
    with patch.object(c,'weather',return_value={}),patch.object(c,'get_settings',return_value={}),patch.object(c,'broadcast',side_effect=RuntimeError()) as speak:
        assert c.process(1,'准备带优优出门去公园','d',NOW)['status']=='not_confirmed'
        c.process(1,'准备带优优出门去公园','e',NOW)
        assert speak.call_count==1

def test_explicit_learning_and_candidate_dates():
    assert c.process(1,'优优去公园以后不用提醒湿巾','f',NOW)['status']=='preference_saved'
    with Session() as s:assert s.get(SceneState,1).data['ignored']['park']==['湿巾']
    for i in range(3):
        c.process(1,'妈，你记得带水杯',str(i),NOW+timedelta(days=i))
    with Session() as s:
        item=s.get(SceneState,1).data['candidates'][0]
        assert item['status']=='suggested' and len(item['dates'])==3
    c.process(1,'妈，你记得带水杯','duplicate-day',NOW)
    with Session() as s:assert len(s.get(SceneState,1).data['candidates'][0]['dates'])==3

def test_preferences_auth_and_delete(client):
    assert client.get('/dashboard/families/1/scene-care',headers=HEADERS).status_code==401
    login(client)
    path='/dashboard/families/1/scene-care'
    assert client.put(path,headers=HEADERS,json={'enabled':False,'school':['水杯'],'park':[]}).status_code==200
    assert client.get(path,headers=HEADERS).json()['enabled'] is False
    assert client.put(path,headers=HEADERS,json={'enabled':True,'school':['未知'],'park':[]}).status_code==422
    assert client.delete(path,headers=HEADERS).status_code==200
    assert client.get(path,headers=HEADERS).json()['ignored']=={}

def test_native_route_preserves_task_alongside_scene(client):
    login(client)
    import uuid
    with patch.object(c,'weather',return_value={}),patch.object(c,'get_settings',return_value={}),patch.object(c,'broadcast',return_value='家庭屏') as speak,patch('app.voice_tasks.extract',return_value={'tasks':[{'title':'买牛奶','quote':'记得买牛奶','person':None,'time_text':None}]}) as extract:
        r=client.post('/dashboard/families/1/voice-tasks',headers=HEADERS,json={'text':'宸宸准备出门上学，记得买牛奶','request_id':str(uuid.uuid4())})
        assert r.status_code==200 and r.json()['tasks'][0]['title']=='买牛奶'
        speak.assert_called_once();extract.assert_called_once()
