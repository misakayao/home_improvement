from unittest.mock import patch
from cryptography.fernet import Fernet
from sqlalchemy import text
from app import voiceprints as v
from app.db import Session
from test_workflows import clean
from test_dashboard import client,login,HEADERS

def key(tmp_path,monkeypatch):
    path=tmp_path/'key';path.write_bytes(Fernet.generate_key());monkeypatch.setenv('VOICEPRINT_KEY_FILE',str(path))

def test_clustering_label_isolation_delete(client,tmp_path,monkeypatch):
    key(tmp_path,monkeypatch);login(client);base='/dashboard/families/1'
    assert v.observe(1,b'not-audio')['status']=='disabled'
    assert client.put(base+'/voiceprints-collection',headers=HEADERS,json={'enabled':True}).status_code==422
    client.put(base+'/voiceprints-collection',headers=HEADERS,json={'enabled':True,'consent':True})
    with patch.object(v,'embedding',return_value=[1.,0.]):
        a=v.observe(1,b'one');b=v.observe(1,b'two');c=v.observe(1,b'three')
        assert a['cluster_id']==b['cluster_id']==c['cluster_id']
        p=client.get(base+'/voiceprints',headers=HEADERS).json()['profiles'][0]
        assert p['samples']==3 and not p['labeled']
        v.observe(1,b'three')
        assert client.get(base+'/voiceprints',headers=HEADERS).json()['profiles'][0]['samples']==3
        with Session() as s:
            encrypted=s.execute(text('SELECT templates FROM voiceprints WHERE id=:id'),{'id':p['id']}).scalar()
            assert '[1.0' not in encrypted and v.unseal(encrypted)==[[1.,0.]]*3
        assert client.put(base+f"/voiceprints/{p['id']}/label",headers=HEADERS,json={'name':'测试家人','consent':True}).status_code==200
        assert v.observe(1,b'four')['status']=='recognized'
        assert v.observe(2,b'one')['status']=='disabled'
        assert client.delete(base+f"/voiceprints/{p['id']}",headers=HEADERS).status_code==200
        assert client.get(base+'/voiceprints',headers=HEADERS).json()['profiles']==[]

def test_quality_unknown_and_no_auth(client):
    assert client.get('/dashboard/families/1/voiceprints',headers=HEADERS).status_code==401
    login(client)
    assert client.put('/dashboard/families/1/voiceprints-collection',json={'enabled':True,'consent':True}).status_code==403
    import io,wave
    data=io.BytesIO()
    with wave.open(data,'wb') as w:w.setnchannels(1);w.setsampwidth(2);w.setframerate(16000);w.writeframes(b'\0'*16000*2*4)
    import pytest
    from fastapi import HTTPException
    with pytest.raises(HTTPException):v.embedding(data.getvalue())
