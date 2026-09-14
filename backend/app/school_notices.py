"""Notification-derived tasks only: never run scene/device actions from group text."""
import hashlib
from datetime import datetime,timezone
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field,ConfigDict
from sqlalchemy import select
from app.dashboard import authenticated,browser_request
from app.db import Session
from app.models import Family,VoiceCapture,Audit
from app.recording import extract,Transcript
from app.voice_tasks import response

router=APIRouter()
class Notice(BaseModel):
    model_config=ConfigDict(extra='forbid')
    request_id:UUID
    group:str=Field(min_length=1,max_length=120)
    text:str=Field(min_length=1,max_length=1600)
    posted_at:datetime

@router.post('/dashboard/families/{family_id}/school-notices',dependencies=[Depends(authenticated),Depends(browser_request)])
def capture(family_id:int,data:Notice):
    if data.posted_at.tzinfo is None:raise HTTPException(422,'通知时间需要时区')
    key=str(data.request_id)
    digest=hashlib.sha256(('school:'+data.group+'\n'+data.text+'\n'+data.posted_at.isoformat()).encode()).hexdigest()
    def existing(s):
        row=s.scalar(select(VoiceCapture).where(VoiceCapture.family_id==family_id,VoiceCapture.request_id==key))
        if row and row.fingerprint!=digest:raise HTTPException(409,'通知编号内容冲突')
        return row
    with Session() as s:
        if not s.get(Family,family_id):raise HTTPException(404,'家庭不存在')
        old=existing(s)
        if old:return response(old)
    # Original words retained. Relative deadline text remains unresolved, not fabricated.
    proposed=extract(Transcript(text=data.text),family_id=family_id)['tasks']
    with Session.begin() as s:
        s.scalar(select(Family).where(Family.id==family_id).with_for_update())
        old=existing(s)
        if old:return response(old)
        duplicate=s.scalar(select(VoiceCapture).where(VoiceCapture.family_id==family_id,VoiceCapture.fingerprint==digest))
        items=[] if duplicate else [dict(x,status='open',source='school_notification',source_group=data.group,source_posted_at=data.posted_at.isoformat(),deadline_status='needs_review') for x in proposed]
        row=VoiceCapture(family_id=family_id,request_id=key,fingerprint=digest,items=items);s.add(row);s.flush()
        if items:s.add(Audit(family_id=family_id,actor_id=None,action='school_notice_tasks_created',target=f'V{row.id}'))
        return response(row)
