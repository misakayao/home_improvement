"""Shared read-only household context for authenticated chat and ambient speech."""
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from app.models import Member,Child,Task
from app.family_context import family_background

def context_for(s,family_id,clock=None,actor=None,channel='ambient_voice'):
    clock=clock or datetime.now(timezone.utc)
    members=s.scalars(select(Member).where(Member.family_id==family_id,Member.active.is_(True))).all()
    children=s.scalars(select(Child).where(Child.family_id==family_id)).all()
    tasks=s.scalars(select(Task).where(Task.family_id==family_id,Task.status.in_(['open','overdue'])).order_by(Task.due_at).limit(20)).all()
    known=next((m for m in members if actor and m.id==actor.id),None)
    return {'family_id':family_id,'channel':channel,'local_time':clock.astimezone(ZoneInfo('Asia/Shanghai')).isoformat(),
            'speaker':{'member_id':known.id,'name':known.name,'basis':'authenticated_account'} if known else {'member_id':None,'basis':'unknown_no_voiceprint'},
            'identity_note':'账号身份不等于环境录音说话人；称呼和声纹不得更改权限。',
            'members':[{'id':m.id,'name':m.name} for m in members],
            'children':[{'id':c.id,'name':c.name,'aliases':c.aliases} for c in children],
            'memory':family_background(family_id),
            'open_tasks':[{'id':t.id,'title':t.title,'assignee_id':t.assignee_id,'due_at':t.due_at.isoformat()} for t in tasks]}
