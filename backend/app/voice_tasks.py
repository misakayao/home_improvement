"""Automatic voice to-dos, distinct from scheduled reminders and device commands."""
import hashlib
import copy
from datetime import timedelta
from uuid import UUID
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,Field
from sqlalchemy import select
from app.dashboard import authenticated,browser_request
from app.recording import extract,Transcript
from app.models import VoiceCapture,Family,Audit,now
from app.db import Session

router=APIRouter()
class Capture(Transcript):
    request_id:UUID

def response(row):
    return {'saved':True,'tasks':[dict(x,id=f'V{row.id}.{i}') for i,x in enumerate(row.items)]}

def list_tasks(s,family_id):
    rows=s.scalars(select(VoiceCapture).where(VoiceCapture.family_id==family_id).order_by(VoiceCapture.id.desc()).limit(100)).all()
    return [dict(x,id=f'V{row.id}.{i}',created_at=row.created_at.isoformat()) for row in rows for i,x in enumerate(row.items)]

@router.post('/dashboard/families/{family_id}/voice-tasks',dependencies=[Depends(authenticated),Depends(browser_request)])
def capture(family_id:int,data:Capture):
    key=str(data.request_id);fingerprint=hashlib.sha256(data.text.encode()).hexdigest()
    def existing(s):
        row=s.scalar(select(VoiceCapture).where(VoiceCapture.family_id==family_id,VoiceCapture.request_id==key))
        if row and row.fingerprint!=fingerprint:raise HTTPException(409,'语音请求编号重复但内容不同')
        return row
    with Session() as s:
        if not s.get(Family,family_id):raise HTTPException(404,'家庭不存在')
        old=existing(s)
        if old:return response(old)
    from app.scene_care import process
    scene_result=process(family_id,data.text,key)
    # Scene recognition and task extraction are independent outcomes of one utterance.
    proposed=extract(Transcript(text=data.text,speaker_evidence=data.speaker_evidence),family_id=family_id)['tasks']
    with Session.begin() as s:
        s.scalar(select(Family).where(Family.id==family_id).with_for_update())
        old=existing(s)
        if old:return response(old)
        recent=s.scalars(select(VoiceCapture).where(VoiceCapture.family_id==family_id,VoiceCapture.created_at>now()-timedelta(hours=24))).all()
        seen={(x['quote'],x['title']) for row in recent for x in row.items if x.get('status')=='open'}
        items=[dict(x,status='open') for x in proposed if (x['quote'],x['title']) not in seen]
        row=VoiceCapture(family_id=family_id,request_id=key,fingerprint=fingerprint,items=items);s.add(row);s.flush()
        if items:s.add(Audit(family_id=family_id,actor_id=None,action='voice_tasks_auto_created',target=f'V{row.id}'))
        return response(row)

class Update(BaseModel):
    status:str=Field(pattern='^(done|dismissed)$')

@router.post('/dashboard/families/{family_id}/voice-tasks/{capture_id}/{index}',dependencies=[Depends(authenticated),Depends(browser_request)])
def update(family_id:int,capture_id:int,index:int,data:Update):
    with Session.begin() as s:
        row=s.scalar(select(VoiceCapture).where(VoiceCapture.id==capture_id,VoiceCapture.family_id==family_id).with_for_update())
        if not row or index<0 or index>=len(row.items):raise HTTPException(404,'语音待办不存在')
        items=copy.deepcopy(row.items);items[index]['status']=data.status;row.items=items
        s.add(Audit(family_id=family_id,actor_id=None,action='voice_task_'+data.status,target=f'V{capture_id}.{index}'))
        return {'ok':True}
