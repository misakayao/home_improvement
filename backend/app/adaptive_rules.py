"""Versioned household reminder policies: draft -> shadow -> active -> paused.

Rules are data, not executable code. Observations never authorize device tools.
"""
import copy
import re
from datetime import datetime, timedelta
from uuid import uuid4
from typing import Literal
from zoneinfo import ZoneInfo
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.db import Session
from app.scene_care import locked, broadcast
from app.dashboard import authenticated,browser_request

router=APIRouter()
deps=[Depends(authenticated),Depends(browser_request)]

class Policy(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(min_length=2,max_length=60)
    cues:list[str]=Field(min_length=2,max_length=6)
    message:str=Field(min_length=2,max_length=160)
    start_hour:int=Field(default=6,ge=0,le=23)
    end_hour:int=Field(default=22,ge=0,le=23)
    cooldown_minutes:int=Field(default=60,ge=30,le=1440)
    candidate_key:str|None=None

def validate(p):
    if p.start_hour>p.end_hour or any(len(c.strip())<2 or len(c)>30 for c in p.cues):
        raise HTTPException(422,'请填写至少两个明确的触发短语、有效时段')
    if re.search(r'小爱同学|小度小度|天猫精灵|Hey Siri|Alexa',p.message,re.I):
        raise HTTPException(422,'提醒文案请勿包含音箱唤醒词')

@router.post('/dashboard/families/{family_id}/adaptive-rules',dependencies=deps)
def create(family_id:int,p:Policy):
    validate(p)
    with Session.begin() as s:
        row,data=locked(s,family_id);rules=data.setdefault('rules',[])
        if len(rules)>=30:raise HTTPException(422,'请先清理旧规则，最多保存30条')
        if p.candidate_key and not any(c['key']==p.candidate_key for c in data.get('candidates',[])):
            raise HTTPException(422,'学习线索不存在')
        rule={'id':str(uuid4()),'version':1,'status':'draft','policy':p.model_dump(),'history':[], 'feedback':{},'shadow_hits':0}
        rules.append(rule);row.data=data
        return rule

def find(data,key):
    rule=next((r for r in data.get('rules',[]) if r['id']==key),None)
    if not rule:raise HTTPException(404,'规则不存在')
    return rule

def snapshot(rule):
    rule['history']=(rule.get('history',[])+[{'version':rule['version'],'policy':copy.deepcopy(rule['policy']),'status':rule['status']}])[-10:]
    rule['version']+=1

@router.put('/dashboard/families/{family_id}/adaptive-rules/{key}',dependencies=deps)
def edit(family_id:int,key:str,p:Policy):
    validate(p)
    with Session.begin() as s:
        row,data=locked(s,family_id);r=find(data,key);snapshot(r)
        r.update(policy=p.model_dump(),status='shadow',shadow_hits=0,feedback={});row.data=data
        return r

class Transition(BaseModel):
    status:Literal['shadow','active','paused','rollback']

@router.post('/dashboard/families/{family_id}/adaptive-rules/{key}/status',dependencies=deps)
def transition(family_id:int,key:str,p:Transition):
    with Session.begin() as s:
        row,data=locked(s,family_id);r=find(data,key)
        if p.status=='rollback':
            if not r.get('history'):raise HTTPException(422,'没有可回退版本')
            old=copy.deepcopy(r['history'][-1]);snapshot(r)
            r.update(policy=old['policy'],status='shadow',shadow_hits=0,feedback={})
        else:
            if p.status=='active' and r.get('shadow_hits',0)<1:raise HTTPException(422,'先完成至少一次试运行命中，再启用')
            r['status']=p.status
        row.data=data;return r

class Feedback(BaseModel):
    request_id:str=Field(max_length=80)
    value:Literal['helpful','irrelevant']

@router.post('/dashboard/families/{family_id}/adaptive-rules/{key}/feedback',dependencies=deps)
def feedback(family_id:int,key:str,p:Feedback):
    with Session.begin() as s:
        row,data=locked(s,family_id);r=find(data,key)
        if not any(e['request_id']==p.request_id and e.get('rule_id')==key for e in data.get('events',[])):
            raise HTTPException(422,'请对真实命中记录反馈')
        r.setdefault('feedback',{})[p.request_id]=p.value
        negatives=sum(v=='irrelevant' for v in r['feedback'].values())
        if negatives>=3:r['status']='paused';r['pause_reason']='累计3次不合时宜反馈，已自动暂停，等待修订试运行'
        row.data=data;return r

@router.delete('/dashboard/families/{family_id}/adaptive-rules/{key}',dependencies=deps)
def remove(family_id:int,key:str):
    with Session.begin() as s:
        row,data=locked(s,family_id);find(data,key)
        data['rules']=[r for r in data['rules'] if r['id']!=key];row.data=data
    return {'ok':True}

def process(family_id,text,request_id,clock):
    if re.search(r'明天|后天|改天|下次|昨天|刚才|如果|假如|比如|例如|他说|她说|电视|故事|[“”"「」]|不去|别去|取消|已经|去了|去过',text):return None
    with Session.begin() as s:
        row,data=locked(s,family_id)
        if not data.get('enabled',True):return None
        old=next((e for e in data.get('events',[]) if e['request_id']==request_id),None)
        if old:return old
        hour=clock.astimezone(ZoneInfo('Asia/Shanghai')).hour
        matches=[r for r in data.get('rules',[]) if r['status'] in ('shadow','active') and all(c in text for c in r['policy']['cues']) and r['policy']['start_hour']<=hour<=r['policy']['end_hour']]
        # Multiple competing rules mean ambiguity, not multiple announcements.
        if len(matches)!=1:return None
        r=matches[0];key='rule:'+r['id'];last=data.get('last',{}).get(key)
        if last and clock-datetime.fromisoformat(last)<timedelta(minutes=r['policy']['cooldown_minutes']):return {'status':'cooldown','message':'同一规则冷却中'}
        data.setdefault('last',{})[key]=clock.isoformat()
        event={'request_id':request_id,'rule_id':r['id'],'version':r['version'],'scene':r['policy']['name'],'at':clock.isoformat(),'message':r['policy']['message'],'status':'shadow' if r['status']=='shadow' else 'reserved'}
        if r['status']=='shadow':r['shadow_hits']=r.get('shadow_hits',0)+1
        data['events']=(data.get('events',[])+[event])[-30:];row.data=data
    if event['status']=='shadow':return event
    try:event['speaker']=broadcast(family_id,None,event['message']);event['status']='submitted'
    except Exception as exc:event.update(status='not_confirmed',error=getattr(exc,'code','RULE_DELIVERY_FAILED'))
    with Session.begin() as s:
        row,data=locked(s,family_id)
        data['events']=[event if e['request_id']==request_id else e for e in data.get('events',[])];row.data=data
    return event
