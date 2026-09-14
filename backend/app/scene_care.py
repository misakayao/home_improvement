"""Conservative, explicit departure cues; bounded editable memory, at-most-once delivery."""
import copy
import re
import hashlib
from datetime import timedelta
from zoneinfo import ZoneInfo
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from app.db import Session
from app.models import Family, SceneState, now
from app.dashboard import authenticated, browser_request, weather, get_settings
from app.speakers import broadcast

router = APIRouter()
SCENES = {'school': {'name': '宸宸上学', 'items': ['书包', '水杯']},
          'park': {'name': '优优去公园', 'items': ['水', '纸尿裤', '湿巾', '防蚊', '防晒']}}
ITEMS = {'书包','水杯','水','纸尿裤','湿巾','防蚊','防晒','雨衣','雨具','运动鞋','美术用品','帽子'}

def classify(text):
    # No quoted, hypothetical, deferred, cancelled or retrospective departure.
    if re.search(r'明天|后天|改天|下次|昨天|刚才|如果|要是|假如|他说|她说|电视|故事|[“”"「」]|(?:不|别|取消).{0,4}(?:去|出门|上学)|已经.{0,3}(?:到|回来)|去了|去过', text):
        return None
    if not re.search(r'准备.{0,10}(?:出门|上学|去公园)|(?:出门|出发|走了)|现在.{0,8}去公园', text):
        return None
    school = bool(re.search(r'宸宸|大宝',text) and re.search(r'上学|学校',text))
    park = bool(re.search(r'优优|二宝',text) and '公园' in text)
    return ('school' if school else 'park') if school != park else None

def feedback(text):
    # Only explicit long-term instruction naming the scene and exact item.
    scene = 'school' if re.search(r'宸宸|大宝',text) and re.search(r'上学|学校',text) else 'park' if re.search(r'优优|二宝',text) and '公园' in text else None
    match = re.search(r'以后(不用|不要|恢复|继续)提醒(?:带)?(书包|水杯|纸尿裤|湿巾|防蚊|防晒|雨衣|雨具|运动鞋|美术用品|帽子|水)[。！!，,\s]*$', text)
    return (scene, match[2], match[1] in ('不用','不要')) if scene and match else None

def locked(s,family_id):
    family = s.scalar(select(Family).where(Family.id==family_id).with_for_update())
    if not family: raise HTTPException(404,'家庭不存在')
    row=s.get(SceneState,family_id)
    if row is None: row=SceneState(family_id=family_id,data={});s.add(row);s.flush()
    return row,copy.deepcopy(row.data)

def make_message(scene, text, settings, forecast, clock, ignored):
    items=list(SCENES[scene]['items'])
    local=clock.astimezone(ZoneInfo(settings.get('location',{}).get('timezone','Asia/Shanghai')))
    if scene=='school':
        from app.family_context import PROFILES
        aliases=next((p['aliases']+[p['name']] for p in PROFILES.get(1,{}).get('people',[]) if p['name']=='宸宸'),['大宝'])
        # Resolve child IDs from this family's stored schedule, never another child's classes.
        child_ids=settings.get('_school_child_ids',[])
        subjects=[l['subject'] for l in settings.get('lessons',[]) if l['weekday']==local.isoweekday() and l['child_id'] in child_ids]
        if any(re.search('体育|足球',v) for v in subjects):items.append('运动鞋')
        if any('美术' in v for v in subjects):items.append('美术用品')
    rain=None
    if forecast.get('status')=='ok':
        periods=forecast.get('dayparts',[])
        label='早上' if local.hour<11 else '中午' if local.hour<16 else '晚上'
        period=next((p for p in periods if p['date']==local.date().isoformat() and p['label']==label),{})
        rain=period.get('rain_max')
        if rain is not None and rain>=40:items.append('雨衣' if scene=='school' else '雨具')
    selected=[]
    for item in items:
        already=re.search(re.escape(item)+r'.{0,3}(?:已经|已|带好|装好|带了|装了|准备好)',text) or re.search(r'(?:已经|已|带好了|带了|装好了|装了).{0,3}'+re.escape(item),text)
        if item not in ignored and not already:selected.append(item)
    if not selected:return ''
    prefix='宸宸上学前，检查一下' if scene=='school' else '带优优去公园，记得准备'
    message=prefix+'、'.join(selected)+'。'
    if rain is not None and rain>=40 and ('雨衣' in selected or '雨具' in selected):message+='出门时段可能有雨。'
    if forecast.get('status')!='ok' or rain is None:message+='天气暂未确认，出门看看是否需要雨具。'
    return message

def process(family_id,text,request_id,clock=None):
    # These two personal scenes belong only to the configured household.
    if family_id!=1:return None
    clock=clock or now();scene=classify(text);change=feedback(text)
    candidate=re.search(r'(妈|妈妈|爸|爸爸|奶奶|姥姥|爷爷|姥爷)[，,\s]*(?:你)?(?:记得|别忘了)([^。！？!?]{2,160})',text)
    if candidate and re.search(r'如果|假如|比如|例如|他说|她说|[“”"「」]|xxx|XXX|某某',text):candidate=None
    if not scene and not change and candidate:
        with Session.begin() as s:
            row,data=locked(s,family_id)
            items=data.get('candidates',[])
            action=candidate[2].strip();key=hashlib.sha256((candidate[1]+action).encode()).hexdigest()[:16]
            item=next((x for x in items if x['key']==key),None)
            if item is None:
                item={'key':key,'addressed_as':candidate[1],'action':action,'dates':[], 'status':'observing', 'reason':'称呼未对应到家庭成员，触发条件与重复需求待明确'};items.append(item)
            date=clock.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
            item['dates']=sorted(set(item['dates']+[date]))[-7:]
            item['status']='suggested' if len(item['dates'])>=3 else 'observing'
            if item['status']=='suggested':item['reason']='相同称呼与嘱咐在至少3个不同日期出现，建议明确触发场景后设为提醒；尚未执行'
            data['candidates']=items[-30:];row.data=data
        # This is also an explicit present-tense to-do: normal extraction continues.
        return None
    if not scene and not change:
        from app.adaptive_rules import process as adaptive_process
        return adaptive_process(family_id,text,request_id,clock)
    with Session.begin() as s:
        row,data=locked(s,family_id)
        prior=next((e for e in data.get('events',[]) if e['request_id']==request_id),None)
        if prior:return prior
        if change:
            key,item,disable=change;ignored=set(data.setdefault('ignored',{}).get(key,[]))
            ignored.add(item) if disable else ignored.discard(item)
            data['ignored'][key]=sorted(ignored)
            event={'request_id':request_id,'scene':key,'status':'preference_saved','message':('不再提醒：' if disable else '恢复提醒：')+item,'at':clock.isoformat()}
        else:
            if not data.get('enabled',True):return {'status':'disabled','message':'场景提醒已关闭'}
            previous=data.get('last',{}).get(scene)
            from datetime import datetime
            if previous and clock-datetime.fromisoformat(previous)<timedelta(minutes=30):return {'status':'cooldown','message':'同一场景30分钟内不重复提醒'}
            # Reserve BEFORE network I/O. A crash or uncertain delivery must not replay audio.
            data.setdefault('last',{})[scene]=clock.isoformat()
            event={'request_id':request_id,'scene':scene,'status':'reserved','message':'','at':clock.isoformat()}
        data['events']=(data.get('events',[])+[event])[-30:];row.data=data
        ignored=data.get('ignored',{}).get(scene,[])
    if change:return event
    try:
        settings=get_settings(family_id)
        from app.models import Child
        with Session() as s:
            settings=dict(settings)
            settings['_school_child_ids']=[c.id for c in s.scalars(select(Child).where(Child.family_id==family_id)).all() if c.name in ('宸宸','大宝') or set(c.aliases or []) & {'宸宸','大宝'}]
        content=make_message(scene,text,settings,weather(family_id),clock,ignored)
        event['message']=content
        if content:
            event['speaker']=broadcast(family_id,None,content)
            event['status']='submitted'
        else:event['status']='nothing_to_remind'
    except Exception as exc:
        # Never repeat a possibly delivered announcement; expose failure for review.
        event['status']='not_confirmed';event['error']=getattr(exc,'code','SCENE_DELIVERY_FAILED')
    with Session.begin() as s:
        row,data=locked(s,family_id)
        data['events']=[event if e['request_id']==request_id else e for e in data.get('events',[])];row.data=data
    return event

@router.get('/dashboard/families/{family_id}/scene-care',dependencies=[Depends(authenticated),Depends(browser_request)])
def view(family_id:int):
    with Session() as s:
        if not s.get(Family,family_id):raise HTTPException(404,'家庭不存在')
        row=s.get(SceneState,family_id);data=row.data if row else {}
        return {'enabled':data.get('enabled',True),'ignored':data.get('ignored',{}),'events':data.get('events',[]),'candidates':data.get('candidates',[]),'rules':data.get('rules',[]),'scenes':SCENES}

class Preference(BaseModel):
    model_config=ConfigDict(extra='forbid')
    enabled:bool
    school:list[str]=[]
    park:list[str]=[]

@router.put('/dashboard/families/{family_id}/scene-care',dependencies=[Depends(authenticated),Depends(browser_request)])
def save(family_id:int,p:Preference):
    if any(x not in ITEMS for x in p.school+p.park):raise HTTPException(422,'物品名称不在场景清单中')
    with Session.begin() as s:
        row,data=locked(s,family_id);data.update(enabled=p.enabled,ignored={'school':sorted(set(p.school)),'park':sorted(set(p.park))});row.data=data
    return {'ok':True}

@router.delete('/dashboard/families/{family_id}/scene-care',dependencies=[Depends(authenticated),Depends(browser_request)])
def forget(family_id:int):
    with Session.begin() as s:
        row,data=locked(s,family_id)
        # Keep cooldowns so erasing history doesn't cause a second announcement.
        row.data={'enabled':data.get('enabled',True),'last':data.get('last',{})}
    return {'ok':True}
