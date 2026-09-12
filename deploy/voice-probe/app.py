"""Read-only XiaoAi text probe. No model, HA credentials, tasks, playback or device writes."""
import base64
import hashlib
import json
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit,urljoin,quote
import httpx
from fastapi import FastAPI,Request,HTTPException
from fastapi.responses import HTMLResponse,Response,JSONResponse
from pydantic import BaseModel,ConfigDict

app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
UA='MiHome/6.0.103 (com.xiaomi.mihome; build:6.0.103.1; iOS 14.4.0) Alamofire/6.0.103 MICO/iOSApp/appStore/6.0.103'
client=httpx.Client(headers={'User-Agent':UA},timeout=15,follow_redirects=False)
lock=threading.Lock()
state={'phase':'未登录','devices':[],'active':False,'last_match':None}
auth={}
try:auth=json.loads(Path('/data/xiaoai_auth.json').read_text())
except (OSError,ValueError):pass


def parse(text):return json.loads(text.removeprefix('&&&START&&&'))


def validate_png(content):
    if not content.startswith(b'\x89PNG\r\n\x1a\n') or len(content)>1024*1024:
        raise ValueError('INVALID_QR_IMAGE')
    return content


def official_url(url):
    p=urlsplit(url)
    return (p.scheme=='https' and p.port in (None,443) and not p.username and not p.password
            and bool(p.hostname) and (p.hostname.endswith('.xiaomi.com') or p.hostname.endswith('.mi.com')))


def get(url,**kwargs):
    for _ in range(6):
        if not official_url(url):raise ValueError('UNEXPECTED_LOGIN_HOST')
        r=client.get(url,**kwargs)
        if r.is_redirect:url=urljoin(url,r.headers['location']);continue
        r.raise_for_status();return r
    raise ValueError('TOO_MANY_REDIRECTS')


def cookies():return {'userId':auth['userId'],'serviceToken':auth['serviceToken']}


def devices():
    d=parse(get('https://api2.mina.mi.com/admin/v2/device_list?master=0&requestId=app_ios_'+secrets.token_hex(10),cookies=cookies()).text)
    if d.get('code')!=0:raise ValueError('DEVICE_LIST_AUTH_FAILED')
    state['devices']=[{'id':v['deviceID'],'name':v.get('name','家庭屏'),'hardware':v.get('hardware','')}
        for v in d.get('data',[]) if v.get('hardware','').upper()=='X8F']
    state['phase']='已登录；请选择客厅家庭屏' if state['devices'] else '已登录，但未发现 X8F 家庭屏，请核对扫码账号'


def extract_new(records,start,cursor):
    output=[]
    for r in sorted(records,key=lambda v:int(v.get('time',0))):
        stamp=int(r.get('time',0))
        if stamp<=max(start,cursor):continue
        cursor=max(cursor,stamp)
        query=r.get('query','')
        if isinstance(query,str) and query.strip().startswith('家庭助手测试'):
            output.append({'text':query[:1000],'timestamp':stamp})
    return output,cursor


@app.middleware('http')
async def local_only(request:Request,call_next):
    host=request.headers.get('host','')
    if host not in ('127.0.0.1:18090','localhost:18090','127.0.0.1:8000','testserver'):
        return JSONResponse({'error':'LOCAL_ONLY'},status_code=403)
    if request.method=='POST' and request.headers.get('x-local-action')!='1':
        return JSONResponse({'error':'LOCAL_ACTION_REQUIRED'},status_code=403)
    origin=request.headers.get('origin')
    if origin and origin not in ('http://127.0.0.1:18090','http://localhost:18090'):
        return JSONResponse({'error':'ORIGIN_DENIED'},status_code=403)
    response=await call_next(request)
    response.headers['Cache-Control']='no-store'
    response.headers['X-Frame-Options']='DENY'
    return response


@app.get('/')
def index():return HTMLResponse(Path('index.html').read_text(encoding='utf-8'))


@app.get('/status')
def status():return {k:state.get(k) for k in ('phase','devices','active','last_match')}


@app.post('/login')
def login():
    with lock:
        try:
            state.update(active=False,last_match=None,devices=[])
            state.pop('lp',None);state.pop('qr_png',None)
            client.cookies.clear()
            device=secrets.token_hex(8).upper()
            d=parse(get('https://account.xiaomi.com/pass/serviceLogin?sid=micoapi&_json=true&deviceId='+device).text)
            location=d['location']
            q=parse(get('https://account.xiaomi.com/longPolling/loginUrl?'+urlsplit(location).query).text)
            png=validate_png(get(q['qr']).content)
            state['lp']=q['lp'];state['qr_png']=png
            state['phase']=q.get('qrTips') or '请用小米账号扫码工具扫描并确认登录'
            state['login_expires']=time.time()+min(300,max(30,int(q.get('timeout',180))))
            return {'ok':True}
        except (httpx.HTTPError,ValueError,KeyError):
            state['phase']='获取二维码失败，请稍后重新生成';return {'ok':False}


@app.get('/qr.png')
def qr():
    if not state.get('qr_png') or time.time()>state.get('login_expires',0):raise HTTPException(404)
    return Response(state['qr_png'],media_type='image/png')


@app.post('/poll-login')
def poll_login():
    global auth
    with lock:
        if not state.get('lp'):return {'done':bool(auth)}
        if time.time()>state.get('login_expires',0):
            state.pop('lp',None);state.pop('qr_png',None);state['phase']='二维码已过期，请重新生成';return {'done':False,'expired':True}
        try:
            d=parse(get(state['lp'],timeout=8).text)
            if not d.get('userId'):return {'done':False}
            callback=d['location']
            security=d.get('ssecurity') or d.get('psecurity')
            if 'nonce' in d and security:
                sign=base64.b64encode(hashlib.sha1(f"nonce={d['nonce']}&{security}".encode()).digest()).decode()
                callback+=('&' if '?' in callback else '?')+'clientSign='+quote(sign,safe='')
            get(callback)
            token=next((c.value for c in client.cookies.jar if c.name=='serviceToken' and c.domain.endswith('mina.mi.com')),None)
            token=token or d.get('serviceToken')
            if not token:raise ValueError('NO_SERVICE_TOKEN')
            auth={'userId':str(d['userId']),'serviceToken':token}
            devices()  # Verify micoapi scope before persisting anything.
            Path('/data').mkdir(exist_ok=True)
            Path('/data/xiaoai_auth.json').write_text(json.dumps(auth))
            state.pop('lp',None);state.pop('qr_png',None)
            return {'done':True}
        except httpx.TimeoutException:return {'done':False}
        except (httpx.HTTPError,ValueError,KeyError):
            state['phase']='登录尚未完成或小爱服务授权失败，请重新扫码';return {'done':False}


class Listen(BaseModel):
    model_config=ConfigDict(extra='forbid')
    device_id:str


@app.post('/devices')
def refresh_devices():
    with lock:
        try:devices();return {'ok':True}
        except (httpx.HTTPError,ValueError,KeyError):state['phase']='请先扫码登录小爱服务';return {'ok':False}


@app.post('/listen')
def listen(data:Listen):
    target=next((d for d in state['devices'] if d['id']==data.device_id),None)
    if not auth or not target:raise HTTPException(400,'请选择已登录账号中的 X8F')
    with lock:
        stamp=int(time.time()*1000)
        state.update(active=True,start=stamp,cursor=stamp,until=time.time()+180,target=target,last_match=None,phase='接收中：请说“小爱同学，家庭助手测试，准备书包”')
    return {'ok':True}


@app.post('/stop')
def stop():
    with lock:state.update(active=False,phase='已停止试验')
    return {'ok':True}


@app.post('/read')
def read():
    with lock:
        if not state['active']:return {'ok':True}
        if time.time()>state['until']:state.update(active=False,phase='三分钟试验已结束');return {'ok':True}
        try:
            cookie={**cookies(),'deviceId':state['target']['id']}
            url='https://userprofile.mina.mi.com/device_profile/v2/conversation?source=dialogu&hardware=X8F&timestamp='+str(int(time.time()*1000))+'&limit=2'
            d=parse(get(url,cookies=cookie).text)
            raw=d.get('data')
            if not raw:return {'ok':True}
            entries=json.loads(raw) if isinstance(raw,str) else raw
            matches,cursor=extract_new(entries.get('records',[]),state['start'],state['cursor'])
            state['cursor']=cursor
            if matches:state.update(last_match=matches[-1],active=False,phase='已收到测试文本；自动停止，未创建任务')
            return {'ok':True}
        except (httpx.HTTPError,ValueError,KeyError,TypeError):
            state.update(active=False,phase='文本获取失败，已停止；需要检查小爱服务兼容性')
            return {'ok':False}
