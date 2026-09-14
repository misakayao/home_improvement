import json
from unittest.mock import patch
from sqlalchemy import text
from app import voiceprints as v
from app.recording import extract,Transcript
from app.db import Session
from test_workflows import clean
from test_dashboard import client,login,HEADERS
from test_voiceprints import key

def enrolled(client,tmp_path,monkeypatch):
    key(tmp_path,monkeypatch);login(client)
    v.collection(1,v.Collection(enabled=True,consent=True))
    with patch.object(v,'embedding',return_value=[1.,0.]):
        a=v.observe(1,b'a');v.observe(1,b'b');v.observe(1,b'c')
        v.label(1,a['cluster_id'],v.Enroll(name='甲',consent=True))
        result=v.observe(1,b'd')
    return a['cluster_id'],result

def test_identity_drives_person_and_context(client,tmp_path,monkeypatch):
    pid,result=enrolled(client,tmp_path,monkeypatch);raw='提醒我明天买牛奶'
    token=v.issue_evidence(1,raw,result)
    reply={'tasks':[{'title':'买牛奶','quote':raw,'person':'我','time_text':'明天'}]}
    with patch('app.recording.model_turn',return_value={'answer':json.dumps(reply,ensure_ascii=False)}) as model:
        task=extract(Transcript(text=raw,speaker_evidence=token),1)['tasks'][0]
        assert task['person']=='甲' and task['assignee_member_id']==1
        assert task['person_basis']=='labeled_voiceprint'
        prompt=model.call_args.args[0][0]['content']
        assert 'labeled_voiceprint' in prompt and '不代表执行人一定是说话人' in prompt
    assert v.resolve_evidence(1,raw,token)['authentication'] is False

def test_evidence_tamper_scope_text_and_revocation(client,tmp_path,monkeypatch):
    pid,result=enrolled(client,tmp_path,monkeypatch);token=v.issue_evidence(1,'我买牛奶',result)
    assert v.resolve_evidence(2,'我买牛奶',token) is None
    assert v.resolve_evidence(1,'妈妈买牛奶',token) is None
    assert v.resolve_evidence(1,'我买牛奶',token+'tamper') is None
    v.delete(1,pid)
    assert v.resolve_evidence(1,'我买牛奶',token) is None

def test_named_other_person_not_overwritten(client,tmp_path,monkeypatch):
    pid,result=enrolled(client,tmp_path,monkeypatch);raw='提醒妈妈明天买牛奶'
    token=v.issue_evidence(1,raw,result)
    with patch('app.recording.model_turn',return_value={'answer':json.dumps({'tasks':[{'title':'买牛奶','quote':raw,'person':'妈妈','time_text':'明天'}]},ensure_ascii=False)}):
        assert extract(Transcript(text=raw,speaker_evidence=token),1)['tasks'][0]['person']=='妈妈'
    assert v.issue_evidence(1,raw,{'status':'unknown'}) is None
