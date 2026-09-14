import io,json,wave
from unittest.mock import patch
import pytest
from app import recording as r
from test_dashboard import client,login,HEADERS
from test_workflows import clean

def wav(seconds=1,rate=16000,channels=1):
    b=io.BytesIO()
    with wave.open(b,'wb') as w:
        w.setnchannels(channels);w.setsampwidth(2);w.setframerate(rate);w.writeframes(b'\0\0'*int(rate*seconds)*channels)
    return b.getvalue()

def test_page_and_static(client):
    assert client.get('/recording').status_code==200
    for asset in ['recording.js','recording.css','vad.js','capture-worklet.js']:assert client.get('/dashboard-assets/'+asset).status_code==200
    assert 'microphone=(self)' in client.get('/recording').headers['permissions-policy']

def test_auth_before_audio(client):
    with patch.object(r,'transcribe') as t:
        assert client.post('/dashboard/recording/transcribe',content=wav(),headers={**HEADERS,'Content-Type':'audio/wav'}).status_code==401
        t.assert_not_called()
    login(client)
    assert client.post('/dashboard/recording/transcribe',content=wav(),headers={'Content-Type':'audio/wav'}).status_code==403
    assert client.post('/dashboard/recording/transcribe',content=wav(),headers={**HEADERS,'Content-Type':'audio/wav','Sec-Fetch-Site':'cross-site'}).status_code==403

def test_transcription(client):
    login(client)
    with patch.object(r,'transcribe',return_value='明天带跳绳') as t:
        response=client.post('/dashboard/recording/transcribe',content=wav(),headers={**HEADERS,'Content-Type':'audio/wav'})
        assert response.json()=={'transcript':'明天带跳绳'} and t.call_count==1

def test_limits(client):
    login(client)
    assert client.post('/dashboard/recording/transcribe',content=b'x',headers=HEADERS).status_code==415
    assert client.post('/dashboard/recording/transcribe',content=b'x'*(r.MAX_BYTES+1),headers={**HEADERS,'Content-Type':'audio/wav'}).status_code==413

@pytest.mark.parametrize('data',[b'bad',wav(.1),wav(33),wav(rate=8000),wav(channels=2),wav()[:-20]])
def test_invalid_audio(data):
    with pytest.raises(Exception) as e:r.decode(data)
    assert e.value.status_code==422

def test_decode():assert len(r.decode(wav()))==16000

def test_busy():
    r._lock.acquire()
    try:
        with pytest.raises(Exception) as e:r.transcribe(wav())
        assert e.value.status_code==429
    finally:r._lock.release()

def test_drafts_read_only(client):
    login(client)
    from app.db import Session
    from app.models import Task
    from sqlalchemy import select,func
    with patch.object(r,'model_turn',return_value={'answer':json.dumps({'tasks':[{'title':'带跳绳','quote':'明天带跳绳','time_text':'明天','person':None}]},ensure_ascii=False)}) as m:
        response=client.post('/dashboard/recording/drafts',json={'text':'明天带跳绳'},headers=HEADERS)
        assert response.status_code==200 and response.json()['saved'] is False
        assert m.call_args.kwargs['use_tools'] is False
    with Session() as s:assert s.scalar(select(func.count()).select_from(Task))==0

@pytest.mark.parametrize('answer',[{'tasks':[{'title':'买东西','quote':'虚构原话'}]},{'tasks':[{'title':'买东西','quote':'明天','person':'张三'}]},{'tasks':[],'skill':'lights_off_all'},{'skill':'lights_off_all'}])
def test_reject_ungrounded_or_tool_output(client,answer):
    login(client)
    with patch.object(r,'model_turn',return_value={'answer':json.dumps(answer)}):
        assert client.post('/dashboard/recording/drafts',json={'text':'明天带跳绳'},headers=HEADERS).status_code==503

def test_empty_drafts(client):
    login(client)
    with patch.object(r,'model_turn',return_value={'answer':'{"tasks":[]}'}):
        assert client.post('/dashboard/recording/drafts',json={'text':'已经买好了，不用买'},headers=HEADERS).json()=={'tasks':[],'saved':False}
