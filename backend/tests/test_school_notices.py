import uuid
from unittest.mock import patch
from test_dashboard import client,login,HEADERS
from test_workflows import clean

def payload():return dict(request_id=str(uuid.uuid4()),group='测试家校群',text='明天带彩笔',posted_at='2026-09-14T21:00:00+08:00')
def test_notice_auth_and_saved_source(client):
 p=payload();url='/dashboard/families/1/school-notices'
 assert client.post(url,json=p,headers=HEADERS).status_code==401
 login(client)
 assert client.post(url,json=p).status_code==403
 with patch('app.school_notices.extract',return_value={'tasks':[dict(title='带彩笔',quote='明天带彩笔',person=None,time_text='明天')]}),patch('app.scene_care.process') as scene:
  r=client.post(url,json=p,headers=HEADERS);assert r.status_code==200
  t=r.json()['tasks'][0];assert t['source']=='school_notification' and t['source_group']==p['group'] and t['deadline_status']=='needs_review'
  assert client.post(url,json=p,headers=HEADERS).json()==r.json()
  assert client.post(url,json={**p,'text':'改了'},headers=HEADERS).status_code==409
  assert not scene.called
def test_notice_requires_time_zone(client):
 login(client);p=payload();p['posted_at']='2026-09-14T21:00:00'
 assert client.post('/dashboard/families/1/school-notices',json=p,headers=HEADERS).status_code==422
