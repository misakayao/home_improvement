"""Local household administrator UI. Its separate password never grants service API access."""
import hashlib
import hmac
import os
import secrets
import time
import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Query
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from sqlalchemy import select, update
from app.db import Session
from app.models import Family, Member, Child, Task, Audit, DashboardSetting
import httpx
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pydantic import model_validator
from sqlalchemy.dialects.postgresql import insert

router = APIRouter()
STATIC = Path(__file__).with_name('dashboard_static')
COOKIE = 'family_dashboard'
TTL = 8 * 60 * 60
_attempts = []
_lock = Lock()


def password():
    try:
        value = Path(os.getenv('DASHBOARD_PASSWORD_FILE', '/run/secrets/dashboard_password')).read_text().strip()
    except OSError:
        raise HTTPException(503, '请先配置管理首页密码') from None
    if len(value) < 16:
        raise HTTPException(503, '管理首页密码至少需要16个字符')
    return value


def signature(value):
    return hmac.new(password().encode(), ('dashboard:' + value).encode(), hashlib.sha256).hexdigest()


def browser_request(request: Request):
    # A custom header plus no CORS prevents cross-origin form/fetch writes.
    if request.headers.get('x-dashboard-request') != '1':
        raise HTTPException(403, '请从家庭首页操作')
    if request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, '请从家庭首页操作')


def authenticated(request: Request, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    try:
        expiry, nonce, sig = request.cookies.get(COOKIE, '').split('.')
        remaining = int(expiry) - time.time()
        valid = 0 < remaining <= TTL and hmac.compare_digest(sig, signature(expiry + '.' + nonce))
    except (ValueError, TypeError):
        valid = False
    if not valid:
        raise HTTPException(401, '请登录家庭首页')


def public_read(request: Request, response: Response):
    browser_request(request)
    response.headers['Cache-Control'] = 'no-store'


@router.get('/admin', include_in_schema=False)
@router.get('/', include_in_schema=False)
def homepage():
    html = (STATIC / 'index.html').read_text(encoding='utf-8')
    for name in ('compat.js', 'app.js', 'style.css', 'home.svg'):
        version = hashlib.sha256((STATIC / name).read_bytes()).hexdigest()[:16]
        html = html.replace('/dashboard-assets/' + name, '/dashboard-assets/' + name + '?v=' + version)
    return HTMLResponse(html, headers={
        'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY',
        'Referrer-Policy': 'no-referrer',
        'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    })


@router.get('/dashboard-assets/{name}', include_in_schema=False)
def asset(name: str):
    if name not in {'compat.js', 'style.css', 'app.js', 'home.svg', 'recording.js', 'recording.css', 'vad.js', 'capture-worklet.js', 'living-scroll.js', 'history-today.js', 'history-days.json', 'history-SOURCES.txt', 'history-LICENSE.txt'}:
        raise HTTPException(404)
    return FileResponse(STATIC / name, headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store'})


class Login(BaseModel):
    password: str = Field(min_length=1, max_length=256)


@router.post('/dashboard/login', dependencies=[Depends(browser_request)])
def login(data: Login, request: Request, response: Response):
    expected = password()
    with _lock:
        now = time.time()
        _attempts[:] = [t for t in _attempts if now - t < 60]
        if len(_attempts) >= 5:
            raise HTTPException(429, '请稍等一分钟再试')
        if not secrets.compare_digest(data.password.encode(), expected.encode()):
            _attempts.append(now)
            raise HTTPException(401, '密码不对，再试一次吧')
        _attempts.clear()
    value = str(int(time.time()) + TTL) + '.' + secrets.token_hex(16)
    response.set_cookie(COOKIE, value + '.' + signature(value), max_age=TTL,
                        httponly=True, samesite='strict', secure=request.url.scheme == 'https', path='/dashboard')
    response.headers['Cache-Control'] = 'no-store'
    return {'ok': True}


@router.post('/dashboard/logout', dependencies=[Depends(browser_request)])
def logout(response: Response):
    response.delete_cookie(COOKIE, path='/dashboard')
    return {'ok': True}


@router.get('/dashboard/session', dependencies=[Depends(authenticated)])
def admin_session():
    return {'admin': True}


@router.get('/home/families', dependencies=[Depends(public_read)])
@router.get('/dashboard/families', dependencies=[Depends(authenticated)])
def families():
    with Session() as s:
        return [{'id': f.id, 'name': f.name} for f in s.scalars(select(Family).order_by(Family.id))]


@router.get('/home/families/{family_id}', dependencies=[Depends(public_read)])
@router.get('/dashboard/families/{family_id}', dependencies=[Depends(authenticated)])
def overview(family_id: int):
    with Session() as s:
        family = s.get(Family, family_id)
        if not family:
            raise HTTPException(404, '家庭不存在')
        members = s.scalars(select(Member).where(Member.family_id == family_id).order_by(Member.id)).all()
        children = s.scalars(select(Child).where(Child.family_id == family_id).order_by(Child.id)).all()
        tasks = s.scalars(select(Task).where(Task.family_id == family_id).order_by(Task.due_at.desc(), Task.id.desc()).limit(1001)).all()
        from app.voice_tasks import list_tasks
        return {'voice_tasks':list_tasks(s,family_id),'name': family.name, 'members': [{'id': m.id, 'name': m.name, 'active': m.active} for m in members],
                'children': [{'id': c.id, 'name': c.name} for c in children],
                'truncated': len(tasks) > 1000,
                'tasks': [{'id': t.id, 'title': t.title, 'assignee_id': t.assignee_id, 'child_id': t.child_id,
                           'status': t.status, 'priority': t.priority, 'due_at': t.due_at.isoformat(),
                           'completed_at': t.completed_at.isoformat() if t.completed_at else None} for t in tasks[:1000]]}


def dashboard_revision(family_id: int):
    # Read committed database state, rather than process-local notifications:
    # this also sees writes from the DingTalk gateway and worker.
    value = {'overview': overview(family_id), 'settings': get_settings(family_id)}
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@router.get('/home/families/{family_id}/stream', dependencies=[Depends(public_read)])
async def dashboard_stream(family_id: int, request: Request):
    first = await asyncio.to_thread(dashboard_revision, family_id)

    async def events():
        previous = first
        yield 'data: ' + json.dumps({'revision': first}) + '\n\n'
        count = 0
        while not await request.is_disconnected():
            await asyncio.sleep(2)
            try:
                revision = await asyncio.to_thread(dashboard_revision, family_id)
                if revision != previous:
                    yield 'data: ' + json.dumps({'revision': revision}) + '\n\n'
                    previous = revision
                else:
                    count += 1
                    if count % 8 == 0:
                        yield ': heartbeat\n\n'
            except Exception:
                yield 'event: unavailable\ndata: {}\n\n'
                return

    return StreamingResponse(events(), media_type='text/event-stream', headers={
        'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no',
    })


class NewTask(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=500)
    child_id: int = Field(gt=0)
    assignee_id: int = Field(gt=0)
    due_at: AwareDatetime


@router.post('/dashboard/families/{family_id}/tasks', dependencies=[Depends(authenticated), Depends(browser_request)])
def create_task(family_id: int, data: NewTask):
    if data.due_at <= datetime.now(timezone.utc):
        raise HTTPException(422, '请选择未来的截止时间')
    with Session.begin() as s:
        member = s.scalar(select(Member).where(Member.id == data.assignee_id, Member.family_id == family_id, Member.active.is_(True)))
        child = s.scalar(select(Child).where(Child.id == data.child_id, Child.family_id == family_id))
        if not member or not child:
            raise HTTPException(422, '请选择本家庭的有效成员和孩子')
        task = Task(family_id=family_id, **data.model_dump(), priority='P1', status='open')
        s.add(task)
        s.flush()
        s.add(Audit(family_id=family_id, actor_id=None, action='dashboard_task_created', target=f'T{task.id}'))
        return {'id': task.id}


@router.post('/dashboard/families/{family_id}/tasks/{task_id}/complete', dependencies=[Depends(authenticated), Depends(browser_request)])
def complete(family_id: int, task_id: int):
    with Session.begin() as s:
        task = s.scalar(select(Task).where(Task.id == task_id, Task.family_id == family_id).with_for_update())
        if not task:
            raise HTTPException(404, '没有找到这件事')
        if task.status != 'done':
            if task.status not in {'open', 'overdue'}:
                raise HTTPException(409, '这件事的状态已经变化，请刷新')
            task.status = 'done'
            task.completed_at = datetime.now(timezone.utc)
            s.add(Audit(family_id=family_id, actor_id=None, action='dashboard_task_completed', target=f'T{task.id}'))
        return {'ok': True}


class Location(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    timezone: str = 'Asia/Shanghai'

    @model_validator(mode='after')
    def valid_timezone(self):
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('未知时区')
        return self


class Lesson(BaseModel):
    child_id: int = Field(gt=0)
    weekday: int = Field(ge=1, le=7)
    time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    subject: str = Field(min_length=1, max_length=80)
    note: str = Field(default='', max_length=160)


DEFAULT_LOCATION = Location(name='西安', latitude=34.25833, longitude=108.92861, timezone='Asia/Shanghai')


class Settings(BaseModel):
    location: Location | None = Field(default_factory=lambda: DEFAULT_LOCATION.model_copy())
    lessons: list[Lesson] = Field(default_factory=list, max_length=200)


@router.get('/home/families/{family_id}/settings', dependencies=[Depends(public_read)])
@router.get('/dashboard/families/{family_id}/settings', dependencies=[Depends(authenticated)])
def get_settings(family_id: int):
    with Session() as s:
        if not s.get(Family, family_id):
            raise HTTPException(404, '家庭不存在')
        row = s.get(DashboardSetting, family_id)
        value = Settings.model_validate(row.value if row else {}).model_dump()
        if value['location'] is None:
            value['location'] = DEFAULT_LOCATION.model_dump()
        return value


@router.put('/dashboard/families/{family_id}/settings', dependencies=[Depends(authenticated), Depends(browser_request)])
def put_settings(family_id: int, data: Settings):
    with Session.begin() as s:
        if not s.get(Family, family_id):
            raise HTTPException(404, '家庭不存在')
        ids = set(s.scalars(select(Child.id).where(Child.family_id == family_id)))
        if any(lesson.child_id not in ids for lesson in data.lessons):
            raise HTTPException(422, '课表中的孩子不属于本家庭')
        value = data.model_dump()
        s.execute(insert(DashboardSetting).values(family_id=family_id, value=value).on_conflict_do_update(
            index_elements=['family_id'], set_={'value': value}))
        s.add(Audit(family_id=family_id, actor_id=None, action='dashboard_settings_updated', target=f'F{family_id}'))
    return {'ok': True}


@router.get('/dashboard/locations', dependencies=[Depends(authenticated)])
def locations(q: str = Query(min_length=2, max_length=80)):
    try:
        r = httpx.get('https://geocoding-api.open-meteo.com/v1/search', params={'name': q, 'count': 8, 'language': 'zh'}, timeout=8)
        r.raise_for_status()
        return [{'name': ' · '.join(filter(None, [v['name'], v.get('admin1'), v.get('country')])),
                 'latitude': v['latitude'], 'longitude': v['longitude'], 'timezone': v.get('timezone', 'Asia/Shanghai')}
                for v in r.json().get('results', [])]
    except (httpx.HTTPError, ValueError, KeyError):
        raise HTTPException(502, '城市查询暂时未连上，请稍后重试') from None


_weather_cache = {}


def daypart_forecast(hourly, timezone_name):
    """Full-day ranges, not a single-hour sample; keep dates for client rollover."""
    zone = ZoneInfo(timezone_name)
    groups = {}
    for i, value in enumerate(hourly.get('time', [])):
        stamp = datetime.fromisoformat(value).replace(tzinfo=zone)
        period = next(((label, start, end) for label, start, end in
                       [('早上', 6, 10), ('中午', 11, 15), ('晚上', 16, 21)]
                       if start <= stamp.hour <= end), None)
        if period is None:
            continue
        key = (stamp.date().isoformat(), *period)
        sample = {}
        for field in ('temperature_2m', 'precipitation_probability'):
            values = hourly.get(field, [])
            sample[field] = values[i] if i < len(values) else None
        groups.setdefault(key, []).append(sample)
    result = []
    for (date, label, start, end), rows in sorted(groups.items(), key=lambda x:(x[0][0], x[0][2])):
        temperatures = [r['temperature_2m'] for r in rows if r['temperature_2m'] is not None]
        rain = [r['precipitation_probability'] for r in rows if r['precipitation_probability'] is not None]
        result.append({'date': date, 'label': label, 'hours': f'{start:02d}–{end:02d}时',
                       'temperature_min': min(temperatures) if temperatures else None,
                       'temperature_max': max(temperatures) if temperatures else None,
                       'rain_max': max(rain) if rain else None,
                       'complete': len(temperatures) == end-start+1 and len(rain) == end-start+1})
    return result


def two_hour_forecast(hourly, timezone_name, now=None):
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(timezone_name)
    result = []
    for i, value in enumerate(hourly.get('time', [])):
        stamp = datetime.fromisoformat(value).replace(tzinfo=zone)
        if stamp <= now or stamp.hour % 2:
            continue
        row = {'time': stamp.isoformat()}
        for field in ('temperature_2m', 'weather_code', 'precipitation_probability', 'is_day'):
            values = hourly.get(field, [])
            row[field] = values[i] if i < len(values) else None
        result.append(row)
        if len(result) == 6:
            break
    return result


@router.get('/home/families/{family_id}/weather', dependencies=[Depends(public_read)])
@router.get('/dashboard/families/{family_id}/weather', dependencies=[Depends(authenticated)])
def weather(family_id: int):
    location = get_settings(family_id).get('location')
    if not location:
        return {'status': 'unconfigured'}
    key = (location['latitude'], location['longitude'], location['timezone'])
    cached = _weather_cache.get(key)
    if cached and time.time() - cached[0] < 600:
        return cached[1]
    try:
        r = httpx.get('https://api.open-meteo.com/v1/forecast', params={
            'latitude': key[0], 'longitude': key[1], 'timezone': key[2], 'forecast_days': 2,
            'current': 'temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m',
            'hourly': 'temperature_2m,weather_code,precipitation_probability,is_day',
            'daily': 'temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset'}, timeout=8)
        r.raise_for_status()
        data = r.json()
        current, daily = data['current'], data['daily']
        if any(current.get(k) is None for k in ('temperature_2m', 'apparent_temperature', 'weather_code')):
            raise ValueError('incomplete weather')
        result = {'status': 'ok', 'current': current, 'daily': daily,
                  'forecast': two_hour_forecast(data.get('hourly', {}), key[2]),
                  'dayparts': daypart_forecast(data.get('hourly', {}), key[2]),
                  'fetched_at': datetime.now(timezone.utc).isoformat(), 'source': 'Open-Meteo'}
        if len(_weather_cache) > 100:
            _weather_cache.clear()
        _weather_cache[key] = (time.time(), result)
        return result
    except (httpx.HTTPError, KeyError, ValueError):
        return {'status': 'unavailable', 'message': '天气暂时未连上，稍后自动重试'}
