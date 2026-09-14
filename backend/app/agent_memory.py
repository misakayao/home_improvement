"""Administrator-owned long-term memory, separate from tasks and permissions."""
import json
from datetime import datetime,timezone
from fastapi import APIRouter,Depends,HTTPException
from pydantic import BaseModel,ConfigDict
from sqlalchemy import text
from app.db import Session
from app.models import Family,Audit
from app.dashboard import authenticated,browser_request
router=APIRouter()
deps=[Depends(authenticated),Depends(browser_request)]

def family(s,fid):
    if not s.get(Family,fid):raise HTTPException(404,'家庭不存在')

@router.get('/dashboard/families/{family_id}/agent-memory',dependencies=deps)
def read(family_id:int):
    with Session() as s:
        family(s,family_id)
        row=s.execute(text('SELECT value,updated_at FROM agent_memories WHERE family_id=:fid'),{'fid':family_id}).first()
        if row:return {'value':row.value,'updated_at':row.updated_at.isoformat()}
        from app.family_context import PROFILES
        return {'value':{'profile':PROFILES.get(family_id,{}),'source':'初始家庭配置'},'updated_at':None}

class Memory(BaseModel):
    model_config=ConfigDict(extra='forbid')
    profile:dict

@router.put('/dashboard/families/{family_id}/agent-memory',dependencies=deps)
def save(family_id:int,p:Memory):
    encoded=json.dumps(p.profile,ensure_ascii=False)
    if len(encoded)>20000:raise HTTPException(422,'记忆过长，请精简到20000字符以内')
    with Session.begin() as s:
        family(s,family_id)
        value={'profile':p.profile,'source':'家庭管理员明确修订','confidence':'user_confirmed','updated_at':datetime.now(timezone.utc).isoformat()}
        s.execute(text('INSERT INTO agent_memories(family_id,value) VALUES (:fid,CAST(:value AS jsonb)) ON CONFLICT(family_id) DO UPDATE SET value=EXCLUDED.value,updated_at=now()'),{'fid':family_id,'value':json.dumps(value,ensure_ascii=False)})
        s.add(Audit(family_id=family_id,actor_id=None,action='agent_memory_updated',target=f'F{family_id}'))
    return {'ok':True}

@router.delete('/dashboard/families/{family_id}/agent-memory',dependencies=deps)
def forget(family_id:int):
    # Persist an empty profile: deleting the row would revive the default facts.
    return save(family_id,Memory(profile={}))
