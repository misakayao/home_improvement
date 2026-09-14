import uuid
from unittest.mock import patch
from test_dashboard import client,login,HEADERS
from test_workflows import clean
from app.db import Session
from app.models import VoiceCapture,Family
from sqlalchemy import select,func

def payload(text='明天买牛奶'):return {'request_id':str(uuid.uuid4()),'text':text}
def extracted():return {'tasks':[{'title':'买牛奶','quote':'明天买牛奶','person':None,'time_text':'明天'}]}

def test_auto_save_without_confirm(client):
 login(client)
 with patch('app.voice_tasks.extract',return_value=extracted()):
  r=client.post('/dashboard/families/1/voice-tasks',json=payload(),headers=HEADERS)
 assert r.status_code==200 and r.json()['saved'] is True
 task=r.json()['tasks'][0];assert task['status']=='open' and task['person'] is None
 home=client.get('/home/families/1',headers=HEADERS).json();assert home['voice_tasks'][0]['id']==task['id']

def test_idempotency_and_dedupe(client):
 login(client);p=payload()
 with patch('app.voice_tasks.extract',return_value=extracted()) as model:
  a=client.post('/dashboard/families/1/voice-tasks',json=p,headers=HEADERS).json()
  assert client.post('/dashboard/families/1/voice-tasks',json=p,headers=HEADERS).json()==a
  assert model.call_count==1
  assert client.post('/dashboard/families/1/voice-tasks',json=payload(),headers=HEADERS).json()['tasks']==[]
  assert client.post('/dashboard/families/1/voice-tasks',json={**p,'text':'不同内容'},headers=HEADERS).status_code==409

def test_no_task_and_auth(client):
 assert client.post('/dashboard/families/1/voice-tasks',json=payload(),headers=HEADERS).status_code==401
 login(client)
 assert client.post('/dashboard/families/1/voice-tasks',json=payload()).status_code==403
 with patch('app.voice_tasks.extract',return_value={'tasks':[]}):
  assert client.post('/dashboard/families/1/voice-tasks',json=payload('已经买好'),headers=HEADERS).json()['tasks']==[]

def test_complete_and_family_scope(client):
 login(client)
 with patch('app.voice_tasks.extract',return_value=extracted()):
  task=client.post('/dashboard/families/1/voice-tasks',json=payload(),headers=HEADERS).json()['tasks'][0]
 row,index=task['id'][1:].split('.')
 assert client.post(f'/dashboard/families/2/voice-tasks/{row}/{index}',json={'status':'done'},headers=HEADERS).status_code==404
 assert client.post(f'/dashboard/families/1/voice-tasks/{row}/{index}',json={'status':'done'},headers=HEADERS).status_code==200
 assert client.get('/home/families/1',headers=HEADERS).json()['voice_tasks'][0]['status']=='done'
