import time
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import app
from app.db import Session
from app.models import Task, Audit, Family, Member, Child
from app import dashboard as d
from test_workflows import clean

PASSWORD = 'test-dashboard-password-only'
HEADERS = {'X-Dashboard-Request': '1'}


@pytest.fixture
def client(tmp_path, monkeypatch):
    file = tmp_path / 'dashboard_password'
    file.write_text(PASSWORD)
    monkeypatch.setenv('DASHBOARD_PASSWORD_FILE', str(file))
    d._attempts.clear()
    d._weather_cache.clear()
    with patch('app.dashboard.httpx.get', side_effect=httpx.ConnectError('offline')), TestClient(app) as c:
        yield c


def login(c):
    response = c.post('/dashboard/login', json={'password': PASSWORD}, headers=HEADERS)
    assert response.status_code == 200
    return response


def payload():
    return {'title': '一起整理书包', 'child_id': 1, 'assignee_id': 1,
            'due_at': (datetime.now(timezone.utc)+timedelta(hours=1)).isoformat()}


def settings():
    return {'location': {'name': '测试城市', 'latitude': 30.27, 'longitude': 120.15, 'timezone': 'Asia/Shanghai'},
            'lessons': [{'child_id': 1, 'weekday': 1, 'time': '08:00', 'subject': '语文', 'note': '带课本'}]}


def test_public_shell_and_assets(client):
    r = client.get('/')
    assert r.status_code == 200 and '在一起' in r.text
    assert "frame-ancestors 'none'" in r.headers['content-security-policy']
    for asset in ['app.js', 'style.css', 'home.svg']:
        assert client.get('/dashboard-assets/'+asset).status_code == 200
    assert client.get('/dashboard-assets/dashboard.py').status_code == 404


@pytest.mark.parametrize('path', ['/families', '/families/1', '/families/1/settings', '/families/1/weather', '/locations?q=Hangzhou'])
def test_read_requires_login(client, path):
    assert client.get('/dashboard'+path).status_code == 401


def test_cookie_csrf_logout_and_service_isolation(client):
    r = login(client)
    assert 'HttpOnly' in r.headers['set-cookie'] and 'SameSite=strict' in r.headers['set-cookie']
    assert client.get('/dashboard/families').status_code == 200
    assert client.get('/dashboard/families').headers['cache-control'] == 'no-store'
    assert client.post('/dashboard/families/1/tasks', json=payload()).status_code == 403
    assert client.post('/dashboard/families/1/tasks', json=payload(), headers={**HEADERS, 'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    with patch('app.main.Path.read_text', return_value='x'*32):
        assert client.post('/v1/commands', json={'message_id':'x','conversation_id':'group-test','sender_id':'001','text':'待办'}).status_code == 401
    assert client.post('/dashboard/logout', headers=HEADERS).status_code == 200
    assert client.get('/dashboard/families').status_code == 401


def test_bad_password_throttled(client):
    for _ in range(5):
        assert client.post('/dashboard/login', json={'password':'wrong'}, headers=HEADERS).status_code == 401
    assert client.post('/dashboard/login', json={'password':PASSWORD}, headers=HEADERS).status_code == 429


def test_expired_tampered_and_rotated_cookie(client, monkeypatch, tmp_path):
    login(client)
    original = client.cookies.get(d.COOKIE)
    client.cookies.clear()
    client.cookies.set(d.COOKIE, original+'tampered', path='/dashboard')
    assert client.get('/dashboard/families').status_code == 401
    client.cookies.clear()
    value = str(int(time.time())-1)+'.nonce'
    client.cookies.set(d.COOKIE,value+'.'+d.signature(value),path='/dashboard')
    assert client.get('/dashboard/families').status_code == 401
    client.cookies.clear()
    login(client)
    rotated=tmp_path/'rotated';rotated.write_text('new-long-dashboard-password')
    monkeypatch.setenv('DASHBOARD_PASSWORD_FILE',str(rotated))
    assert client.get('/dashboard/families').status_code == 401


def test_create_list_complete_idempotent_audit(client):
    login(client)
    r=client.post('/dashboard/families/1/tasks',json=payload(),headers=HEADERS)
    assert r.status_code==200
    tid=r.json()['id']
    assert client.get('/dashboard/families/1').json()['tasks'][0]['title']=='一起整理书包'
    for _ in range(2):
        assert client.post(f'/dashboard/families/1/tasks/{tid}/complete',headers=HEADERS).status_code==200
    with Session() as s:
        assert s.get(Task,tid).status=='done'
        audit=s.scalars(select(Audit).where(Audit.action=='dashboard_task_completed')).all()
        assert len(audit)==1 and audit[0].actor_id is None


def test_family_isolation(client):
    login(client)
    with Session.begin() as s:
        f=Family(name='另一个家庭',conversation_id='other');s.add(f);s.flush()
        m=Member(family_id=f.id,sender_id='other',name='家人',role='admin');s.add(m)
        c=Child(family_id=f.id,name='孩子',aliases=[]);s.add(c);s.flush()
        mid,cid=m.id,c.id
    bad=payload();bad.update(assignee_id=mid,child_id=cid)
    assert client.post('/dashboard/families/1/tasks',json=bad,headers=HEADERS).status_code==422
    tid=client.post('/dashboard/families/1/tasks',json=payload(),headers=HEADERS).json()['id']
    assert client.get('/dashboard/families/2').json()['tasks']==[]
    assert client.post(f'/dashboard/families/2/tasks/{tid}/complete',headers=HEADERS).status_code==404


@pytest.mark.parametrize('change',[{'title':' '},{'due_at':'2020-01-01T00:00:00Z'},{'due_at':'2030-01-01T00:00:00'},{'child_id':999},{'assignee_id':999}])
def test_task_validation(client,change):
    login(client)
    assert client.post('/dashboard/families/1/tasks',json={**payload(),**change},headers=HEADERS).status_code==422


def test_settings_persist_and_validate(client):
    login(client)
    assert client.get('/dashboard/families/1/settings').json()=={'location':d.DEFAULT_LOCATION.model_dump(),'lessons':[]}
    assert client.put('/dashboard/families/1/settings',json=settings(),headers=HEADERS).status_code==200
    assert client.get('/dashboard/families/1/settings').json()==settings()
    bad=settings();bad['lessons'][0]['child_id']=999
    assert client.put('/dashboard/families/1/settings',json=bad,headers=HEADERS).status_code==422
    bad=settings();bad['location']['timezone']='Invalid/Timezone'
    assert client.put('/dashboard/families/1/settings',json=bad,headers=HEADERS).status_code==422
    bad=settings();bad['lessons'][0]['time']='25:00'
    assert client.put('/dashboard/families/1/settings',json=bad,headers=HEADERS).status_code==422


def test_weather_unconfigured_unavailable_and_cache(client):
    login(client)
    assert client.get('/dashboard/families/1/weather').json()['status']=='unavailable'
    client.put('/dashboard/families/1/settings',json=settings(),headers=HEADERS)
    with patch('app.dashboard.httpx.get',side_effect=httpx.ConnectError('offline')):
        assert client.get('/dashboard/families/1/weather').json()['status']=='unavailable'
    response=httpx.Response(200,request=httpx.Request('GET','https://api.open-meteo.com'),json={
        'current':{'temperature_2m':20,'apparent_temperature':19,'weather_code':3},'daily':{}})
    with patch('app.dashboard.httpx.get',return_value=response) as mock:
        assert client.get('/dashboard/families/1/weather').json()['status']=='ok'
        assert client.get('/dashboard/families/1/weather').json()['status']=='ok'
        assert mock.call_count==1


def test_geocoding_failure(client):
    login(client)
    with patch('app.dashboard.httpx.get',side_effect=httpx.ConnectError('offline')):
        assert client.get('/dashboard/locations?q=Hangzhou').status_code==502


@pytest.mark.parametrize('path', ['/families', '/families/1', '/families/1/settings', '/families/1/weather'])
def test_home_reads_without_password(client, path, monkeypatch):
    monkeypatch.setenv('DASHBOARD_PASSWORD_FILE', '/not-configured')
    r = client.get('/home'+path, headers=HEADERS)
    assert r.status_code == 200
    assert r.headers['cache-control'] == 'no-store'
    assert not r.cookies


def test_home_does_not_open_admin_writes(client):
    assert client.get('/admin').status_code == 200
    assert client.get('/dashboard/session').status_code == 401
    assert client.post('/dashboard/families/1/tasks', json=payload(), headers=HEADERS).status_code == 401
    assert client.post('/dashboard/families/1/tasks/1/complete', headers=HEADERS).status_code == 401
    assert client.put('/dashboard/families/1/settings', json=settings(), headers=HEADERS).status_code == 401
    assert client.post('/home/families/1/tasks', json=payload(), headers=HEADERS).status_code == 404
    assert client.put('/home/families/1/settings', json=settings(), headers=HEADERS).status_code == 405
    assert client.get('/home/families', headers={**HEADERS, 'Sec-Fetch-Site':'cross-site'}).status_code == 403


def test_admin_session_and_public_read_after_logout(client):
    login(client)
    assert client.get('/dashboard/session').json() == {'admin': True}
    assert client.post('/dashboard/logout', headers=HEADERS).status_code == 200
    assert client.get('/dashboard/session').status_code == 401
    assert client.get('/home/families', headers=HEADERS).status_code == 200


def test_default_xian_for_existing_empty_location(client):
    login(client)
    data = settings()
    data['location'] = None
    assert client.put('/dashboard/families/1/settings', json=data, headers=HEADERS).status_code == 200
    result = client.get('/home/families/1/settings', headers=HEADERS).json()
    assert result['location'] == d.DEFAULT_LOCATION.model_dump()
    assert result['lessons'] == data['lessons']


def test_unnecessary_schedule_hint_removed(client):
    assert '临时调课请在设置中更新' not in client.get('/').text


def test_two_hour_forecast_crosses_midnight():
    start = datetime(2026,9,12,0)
    hourly = {'time': [(start+timedelta(hours=i)).isoformat() for i in range(48)],
              'temperature_2m': list(range(48)), 'weather_code': [3]*48,
              'precipitation_probability': [20]*48, 'is_day': [0]*48}
    result = d.two_hour_forecast(hourly, 'Asia/Shanghai', datetime(2026,9,12,11,45,tzinfo=timezone.utc))
    assert len(result) == 6
    assert [datetime.fromisoformat(item['time']).hour for item in result] == [20,22,0,2,4,6]
    assert result[2]['time'].startswith('2026-09-13')
    assert result[0]['temperature_2m'] == 20
    assert all(item['precipitation_probability'] == 20 for item in result)


def test_two_hour_forecast_missing_values():
    result = d.two_hour_forecast({'time':['2026-09-12T20:00']}, 'Asia/Shanghai', datetime(2026,9,12,tzinfo=timezone.utc))
    assert result[0]['temperature_2m'] is None
    assert d.two_hour_forecast({}, 'Asia/Shanghai') == []


def test_weather_has_forecast_field(client):
    response=httpx.Response(200,request=httpx.Request('GET','https://api.open-meteo.com'),json={
        'current':{'temperature_2m':20,'apparent_temperature':19,'weather_code':3},'daily':{},'hourly':{}})
    with patch('app.dashboard.httpx.get',return_value=response) as mock:
        result=client.get('/home/families/1/weather',headers=HEADERS).json()
        assert result['forecast'] == []
        assert mock.call_args.kwargs['params']['forecast_days'] == 2
        assert 'precipitation_probability' in mock.call_args.kwargs['params']['hourly']


def test_frontend_asset_versions_follow_content(client):
    import hashlib
    html=client.get('/').text
    for name in ('app.js','style.css','home.svg'):
        version=hashlib.sha256((d.STATIC/name).read_bytes()).hexdigest()[:16]
        url='/dashboard-assets/'+name+'?v='+version
        assert url in html
        response=client.get(url)
        assert response.status_code==200
        assert response.headers['cache-control']=='no-store'


def test_revision_sees_task_and_schedule_changes(client):
    initial=d.dashboard_revision(1)
    assert d.dashboard_revision(1)==initial
    login(client)
    tid=client.post('/dashboard/families/1/tasks',json=payload(),headers=HEADERS).json()['id']
    created=d.dashboard_revision(1)
    assert created!=initial
    client.post(f'/dashboard/families/1/tasks/{tid}/complete',headers=HEADERS)
    completed=d.dashboard_revision(1)
    assert completed!=created
    client.put('/dashboard/families/1/settings',json=settings(),headers=HEADERS)
    assert d.dashboard_revision(1)!=completed


def test_revision_sees_changes_from_separate_session(client):
    initial=d.dashboard_revision(1)
    with Session.begin() as s:
        s.add(Task(family_id=1,**payload(),priority='P1',status='open'))
    assert d.dashboard_revision(1)!=initial


def test_stream_emits_committed_change(client):
    import asyncio,json
    class Connection:
        async def is_disconnected(self): return False
    async def scenario():
        response=await d.dashboard_stream(1,Connection())
        assert response.media_type=='text/event-stream'
        events=response.body_iterator
        first=await anext(events)
        with Session.begin() as s:
            s.add(Task(family_id=1,**payload(),priority='P1',status='open'))
        second=await asyncio.wait_for(anext(events),timeout=4)
        await events.aclose()
        assert json.loads(first[6:])['revision']!=json.loads(second[6:])['revision']
    asyncio.run(scenario())


def test_stream_blocks_cross_site(client):
    assert client.get('/home/families/1/stream').status_code==403
    assert client.get('/home/families/1/stream',headers={**HEADERS,'Sec-Fetch-Site':'cross-site'}).status_code==403
