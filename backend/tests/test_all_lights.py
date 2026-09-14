import json
from unittest.mock import patch
import httpx
import pytest
from app import devices
from app.db import Session
from app.service import handle_command
from test_workflows import clean,command,NOW

@pytest.fixture
def lights(tmp_path,monkeypatch):
    monkeypatch.setenv('ASSISTANT_ENABLED','1')
    token=tmp_path/'token';token.write_text('test')
    path=tmp_path/'devices.json'
    cfg={'families':{'1':{'url':'http://ha.test','token_file':str(token),'devices':{'客厅灯':'light.living','卧室灯':'light.bedroom','已关灯':'light.closed','离线灯':'light.offline','指示灯':'light.plug_indicator_light','夜灯':'light.toilet_night_light','风扇':'fan.room','别名':'light.living'}}}}
    path.write_text(json.dumps(cfg));monkeypatch.setenv('DEVICE_CONFIG_FILE',str(path))
    states={'light.living':'on','light.bedroom':'on','light.closed':'off','light.offline':'unavailable','light.plug_indicator_light':'on','light.toilet_night_light':'on','fan.room':'on'}
    posts=[];control={'lag':False,'fail':False}
    def transport(req):
        if req.method=='POST':
            assert req.url.path=='/api/services/light/turn_off'
            ids=json.loads(req.content)['entity_id'];posts.append(ids)
            assert set(ids)<={'light.living','light.bedroom','light.closed','light.offline','light.toilet_night_light'}
            if control['fail']:raise httpx.ReadTimeout('test',request=req)
            for entity in ids:
                if not control['lag']:states[entity]='off'
            return httpx.Response(200,json=[])
        assert req.url.path=='/api/states'
        return httpx.Response(200,json=[{'entity_id':e,'state':v} for e,v in states.items()])
    real=httpx.Client;monkeypatch.setattr(devices.httpx,'Client',lambda **kw:real(**kw,transport=httpx.MockTransport(transport)))
    return posts,states,control,path,cfg

def test_proposal_then_exact_subset_and_dedup(lights):
    with patch('app.assistant.model_turn') as model:
        r=command('关闭家里所有灯');model.assert_not_called()
    assert r['kind']=='skill_pending' and '共 5 项' in r['reply'] and not lights[0]
    r=command('确认',message='batch-confirm')
    assert r['kind']=='device_batch_partial'
    assert len(lights[0])==1 and set(lights[0][0])=={'light.living','light.bedroom','light.toilet_night_light'}
    assert '离线灯' in r['reply'] and '已关 4 项' in r['reply']
    assert command('确认',message='batch-confirm')==r and len(lights[0])==1
    assert lights[1]['light.plug_indicator_light']=='on' and lights[1]['fan.room']=='on'

def test_cancel_and_nonadmin(lights):
    assert command('关掉所有的灯')['kind']=='skill_pending'
    assert command('取消')['kind']=='proposal_cancelled' and not lights[0]
    assert command('关闭家里所有灯',sender='003')['kind']=='rejected' and not lights[0]

def test_config_change_requires_new_confirmation(lights):
    command('关闭家里所有灯')
    lights[4]['families']['1']['devices']['新灯']='light.new'
    lights[3].write_text(json.dumps(lights[4]))
    assert command('确认')['kind']=='rejected' and not lights[0]

def test_timeout_not_retried(lights):
    command('关闭家里所有灯');lights[2]['fail']=True
    r=command('确认',message='timeout-confirm')
    assert r['kind']=='device_batch_uncertain'
    assert command('确认',message='timeout-confirm')==r and len(lights[0])==1

def test_no_false_completion_and_already_off(lights):
    command('关闭全屋灯');lights[2]['lag']=True
    assert command('确认')['kind']=='device_batch_partial'
    lights[1].update({'light.living':'off','light.bedroom':'off','light.offline':'off','light.toilet_night_light':'off'})
    command('关闭全屋灯');count=len(lights[0])
    assert command('确认')['kind']=='device_batch_completed' and len(lights[0])==count

def test_voice_same_confirmation(lights):
    with Session.begin() as s:
        r=handle_command(s,{'message_id':'voice-all','conversation_id':'group-test','sender_id':'001','source':'voice','text':'关闭家里所有灯'},NOW)
    assert r['kind']=='skill_pending' and not lights[0]

@pytest.mark.parametrize('text',['不要关闭家里所有灯','一分钟后关闭所有灯','关闭客厅所有灯','如果我走了关闭所有灯'])
def test_not_misclassified(text):assert not devices.all_off_command(text)
