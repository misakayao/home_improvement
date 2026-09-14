import os
import secrets
from typing import Literal
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Depends
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import text,select
from app.models import Family,Member,JoinRequest
from app.db import Session
from app.service import handle_command, AccessDenied, IdempotencyConflict

app=FastAPI(title='Family OS Core',version='0.1.0',docs_url=None,redoc_url=None,openapi_url=None)

from app.scene_care import router as scene_router
app.include_router(scene_router)
from app.adaptive_rules import router as adaptive_router
app.include_router(adaptive_router)
from app.agent_memory import router as memory_router
app.include_router(memory_router)


class Command(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    message_id: str=Field(min_length=1,max_length=200)
    conversation_id: str=Field(min_length=1,max_length=200)
    sender_id: str=Field(min_length=1,max_length=100)
    text: str=Field(min_length=1,max_length=2000)
    source: Literal['text','voice']='text'


def authenticate(x_service_key: str=Header(default='')):
    try:
        expected=Path(os.getenv('SERVICE_KEY_FILE','/run/secrets/service_key')).read_text().strip()
    except OSError:
        raise HTTPException(401,'authentication required') from None
    if len(expected)<32 or not secrets.compare_digest(x_service_key,expected):
        raise HTTPException(401,'authentication required')


@app.get('/health')
def health():
    try:
        with Session() as s:s.execute(text('SELECT 1'))
        return {'status':'ok','service':'family-os-core','version':'0.1.0'}
    except Exception:
        raise HTTPException(503,'database unavailable') from None


@app.post('/v1/commands',dependencies=[Depends(authenticate)])
def command(data:Command):
    try:
        with Session.begin() as s:
            return handle_command(s,data.model_dump(exclude_defaults=True))
    except AccessDenied:
        raise HTTPException(403,'member or conversation not authorized') from None
    except IdempotencyConflict:
        raise HTTPException(409,'message ID payload conflict') from None


class MemberQuery(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    conversation_id: str=Field(min_length=1,max_length=200)
    sender_id: str=Field(min_length=1,max_length=100)


@app.post('/v1/members/authorize',dependencies=[Depends(authenticate)])
def authorize(data:MemberQuery):
    with Session() as s:
        permitted=s.scalar(select(Member.id).join(Family).where(Family.conversation_id==data.conversation_id,Member.sender_id==data.sender_id,Member.active.is_(True)))
        return {'allowed':permitted is not None}


@app.post('/v1/private-commands',dependencies=[Depends(authenticate)])
def private_command(data:Command):
    from app.join import admin_command
    from app.service import result
    import hashlib
    import re
    # Resolve only from authenticated sender membership; never trust the private conversation ID as a family ID.
    original_conversation=data.conversation_id
    selected=None
    match=re.fullmatch(r'家庭\s+F([1-9]\d{0,8})\s*[|｜]\s*(.+)',data.text,re.S)
    if match:
        selected=int(match[1])
        data=data.model_copy(update={'text':match[2].strip()})
    approval=admin_command(data.text)
    with Session() as s:
        query=select(Family).join(Member).where(Member.sender_id==data.sender_id,Member.active.is_(True))
        if selected is not None:query=query.where(Family.id==selected)
        if approval:query=query.where(Member.role=='admin')
        if approval and data.text!='入群申请':
            match=re.match(r'^(?:批准加入|拒绝加入) (J[1-9]\d{0,8})(?:\s|$)',data.text)
            if not match:raise HTTPException(422,'request ID required')
            query=query.join(JoinRequest,JoinRequest.family_id==Family.id).where(JoinRequest.id==int(match[1][1:]))
        families=s.scalars(query.order_by(Family.id)).all()
        if not families:raise HTTPException(403,'active family membership and command role required')
        if len(families)>1:
            return result('你关联了多个家庭，请明确本次操作对象：\n'+
                          '\n'.join(f'F{f.id}：{f.name}' for f in families)+
                          '\n发送“家庭 F编号 | 原指令”，例如“家庭 F1 | 今日待办”。','family_selection_required')
        private_key=hashlib.sha256((original_conversation+'\0'+data.message_id).encode()).hexdigest()
        data=data.model_copy(update={'conversation_id':families[0].conversation_id,'message_id':'private:'+private_key})
    return command(data)


from app.dashboard import router as dashboard_router
app.include_router(dashboard_router)
from app.recording import router as recording_router
app.include_router(recording_router)
from app.voice_tasks import router as voice_tasks_router
app.include_router(voice_tasks_router)

from app.voiceprints import router as voiceprint_router
app.include_router(voiceprint_router)

from app.school_notices import router as school_notices_router
app.include_router(school_notices_router)
