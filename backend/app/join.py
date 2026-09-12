from datetime import timedelta
from sqlalchemy import select, update
from app.models import JoinRequest, Member, Family, Audit, now
from app.dingtalk_push import PushError

def applicant_command(text):
    return text == '申请状态' or text == '申请加入' or text.startswith('申请加入 ')

def admin_command(text):
    return text == '入群申请' or text.split(' ',1)[0] in ('批准加入','拒绝加入')

def apply(s,family,sender,text,clock):
    from app.service import result,DomainError
    existing=s.scalar(select(Member).where(Member.family_id==family.id,Member.sender_id==sender))
    if existing:
        return result('你已是家庭成员。' if existing.active else '该账号已停用，请联系管理员。')
    item=s.scalar(select(JoinRequest).where(JoinRequest.family_id==family.id,JoinRequest.sender_id==sender))
    if item:return result(f'J{item.id} 申请状态：{item.status}。','join_status',f'J{item.id}')
    if text=='申请状态':return result('你尚未提交申请。发送“申请加入 称呼”。')
    name=text.partition(' ')[2].strip()
    if not name or len(name)>60 or any(c in name for c in '\r\n|｜'):
        raise DomainError('请发送“申请加入 称呼”，例如“申请加入 妈妈”；称呼最多 60 字。')
    admin=s.scalar(select(Member).where(Member.family_id==family.id,Member.role=='admin',Member.active.is_(True)).order_by(Member.id))
    if not admin:raise DomainError('当前没有在用管理员，请联系维护人员。')
    item=JoinRequest(family_id=family.id,sender_id=sender,name=name,admin_id=admin.id,created_at=clock,available_at=clock)
    s.add(item);s.flush()
    s.add(Audit(family_id=family.id,actor_id=None,action='join_requested',target=f'J{item.id}'))
    return result(f'已提交 J{item.id}，等待管理员确认；私聊通知已排队。可发送“申请状态”查询。','join_pending',f'J{item.id}')

def review(s,family,actor,text,clock):
    from app.service import result,DomainError,owned,fields,audit
    if actor.role!='admin':raise DomainError('加入申请请由家庭管理员处理。')
    if text=='入群申请':
        rows=s.scalars(select(JoinRequest).where(JoinRequest.family_id==family.id,JoinRequest.status=='pending').order_by(JoinRequest.id).limit(30)).all()
        return result('\n'.join(f'J{x.id}｜{x.name}｜私聊通知：{x.notice_status}' for x in rows) or '没有待处理申请。')
    command,_,body=text.partition(' ')
    rid,role=fields(body,2) if command=='批准加入' else (body.strip(),None)
    item=owned(s,JoinRequest,family,rid,'J')
    if item.status!='pending':return result(f'J{item.id} 已处理：{item.status}。')
    if command=='批准加入':
        if role not in ('家长','照护者'):raise DomainError('角色请选择“家长”或“照护者”，不授予管理员。')
        if s.scalar(select(Member).where(Member.family_id==family.id,Member.sender_id==item.sender_id)):
            raise DomainError('账号已有成员记录，请核查，未自动更改其权限。')
        s.add(Member(family_id=family.id,sender_id=item.sender_id,name=item.name,role='parent' if role=='家长' else 'caregiver',decision_maker=role=='家长',active=True))
        item.status='approved'
    else:item.status='rejected'
    if item.notice_status in ('pending','retry'):item.notice_status='cancelled'
    audit(s,family,actor,'join_'+item.status,f'J{item.id}')
    return result(f'J{item.id} 已'+('批准，角色：'+role+'。成员现在可在绑定群使用机器人。' if role else '拒绝。'),'join_'+item.status,f'J{item.id}')

def deliver_join(session_factory,sender,clock=None):
    clock=clock or now()
    with session_factory.begin() as s:
        s.execute(update(JoinRequest).where(JoinRequest.notice_status=='sending',JoinRequest.available_at<clock).values(notice_status='unknown',error_code='WORKER_INTERRUPTED'))
        item=s.scalar(select(JoinRequest).where(JoinRequest.notice_status.in_(['pending','retry']),JoinRequest.available_at<=clock).order_by(JoinRequest.id).with_for_update(skip_locked=True).limit(1))
        if not item:return 'idle'
        admin=s.get(Member,item.admin_id)
        if item.status!='pending' or not admin.active or admin.role!='admin':
            item.notice_status='cancelled';return 'cancelled'
        family=s.get(Family,item.family_id)
        destination=admin.sender_id;identifier=item.id
        content=f'【加入申请 J{item.id}】\n家庭：{family.name}\n申请称呼（对方自填）：{item.name}\n请核对群内申请人后，在这里回复：\n批准加入 J{item.id} | 家长\n或：批准加入 J{item.id} | 照护者\n或：拒绝加入 J{item.id}\n家长具有规则投票资格；两种角色均不是管理员。'
        item.notice_status='sending';item.attempts+=1;item.available_at=clock+timedelta(minutes=2)
    try:
        sender.send_private(destination,content);status,code='sent',None
    except PushError as e:status,code=e.kind,e.code
    with session_factory.begin() as s:
        item=s.get(JoinRequest,identifier)
        if status=='retry' and item.attempts>=3:status='failed'
        item.notice_status=status;item.error_code=code
        if status=='retry':item.available_at=clock+timedelta(seconds=60*2**(item.attempts-1))
    return status
